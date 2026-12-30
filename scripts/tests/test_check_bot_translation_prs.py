"""
Tests for the check_bot_translation_prs.py script.
"""

import json
import subprocess

from ..check_bot_translation_prs import (
    base_ref_exists,
    check_language_completeness,
    check_source_key_loss,
    configured_languages,
    message_keys,
    run_checks,
)


def _source(n_keys, prefix='key'):
    return json.dumps({f'{prefix}.{i}': f'String {i}' for i in range(n_keys)})


def test_message_keys_handles_empty_text():
    assert message_keys('') == set()
    assert message_keys('{"a": "A", "b": "B"}') == {'a', 'b'}


def test_new_source_file_is_never_an_error():
    assert check_source_key_loss('new.json', None, _source(5)) is None


def test_small_loss_passes():
    base = _source(100)
    new = json.dumps({f'key.{i}': f'String {i}' for i in range(10, 100)})  # 10% removed
    assert check_source_key_loss('app.json', base, new) is None


def test_large_loss_fails_and_names_removed_keys():
    base = _source(100)
    new = json.dumps({f'key.{i}': f'String {i}' for i in range(50, 100)})  # 50% removed
    error = check_source_key_loss('app.json', base, new)
    assert error.startswith('app.json: 50 of 100 source keys (50%) were removed')
    assert 'key.0' in error


def test_added_keys_do_not_offset_removed_keys():
    base = _source(100)
    new = json.loads(_source(100, prefix='renamed'))
    error = check_source_key_loss('app.json', base, json.dumps(new))
    assert '100 of 100' in error


def test_small_files_only_fail_when_emptied():
    assert check_source_key_loss('small.json', _source(5), _source(1)) is None
    assert check_source_key_loss('small.json', _source(5), '{}') == 'small.json: all 5 source keys were removed.'


def test_language_completeness(tmp_path):
    complete = tmp_path / 'complete' / 'messages'
    partial = tmp_path / 'partial' / 'messages'
    for directory, langs in ((complete, ['ar', 'es_419']), (partial, ['ar'])):
        directory.mkdir(parents=True)
        for lang in langs:
            (directory / f'{lang}.json').write_text('{}')

    errors = check_language_completeness([str(complete), str(partial), str(partial)], ['es_419', 'ar'])
    assert errors == [f'{partial}: missing translation files for es_419.']


def test_configured_languages(tmp_path):
    config = tmp_path / 'config.json'
    config.write_text(json.dumps({'languages': [{'edxLang': 'es-419', 'repoLang': 'es_419'},
                                                {'edxLang': 'ar', 'repoLang': 'ar'}]}))
    assert configured_languages(str(config)) == ['es_419', 'ar']


def test_language_file_missing_new_keys_fails(tmp_path):
    """
    A translate run that skipped a language leaves that language's old file in place without the new keys.
    """
    messages = tmp_path / 'app' / 'messages'
    messages.mkdir(parents=True)
    (messages.parent / 'transifex_input.json').write_text(_source(12))
    (messages / 'ar.json').write_text(_source(12))
    (messages / 'es_419.json').write_text(_source(10))  # old file: key.10 and key.11 never translated

    errors = check_language_completeness([str(messages)], ['ar', 'es_419'])
    assert errors == [f'{messages}: translation files missing source keys: es_419 (2 of 12, first: key.10).']

    (messages / 'es_419.json').write_text(_source(12))
    assert not check_language_completeness([str(messages)], ['ar', 'es_419'])


def _git_repo_with_app(tmp_path, monkeypatch, n_keys=40):
    """
    Make a git repo with one translated app and return (base sha, source path, messages dir, config path).
    """
    monkeypatch.chdir(tmp_path)
    subprocess.run(['git', 'init', '-q'], check=True)
    subprocess.run(['git', 'config', 'user.email', 'test@example.com'], check=True)
    subprocess.run(['git', 'config', 'user.name', 'Test'], check=True)

    source = tmp_path / 'translations' / 'app' / 'src' / 'i18n' / 'transifex_input.json'
    messages = source.parent / 'messages'
    messages.mkdir(parents=True)
    source.write_text(_source(n_keys))
    for lang in ('ar', 'es_419'):
        (messages / f'{lang}.json').write_text(_source(n_keys))
    config = tmp_path / 'config.json'
    config.write_text(json.dumps({'languages': [{'repoLang': 'ar'}, {'repoLang': 'es_419'}]}))
    subprocess.run(['git', 'add', '-A'], check=True)
    subprocess.run(['git', 'commit', '-q', '-m', 'base'], check=True)
    base = subprocess.run(['git', 'rev-parse', 'HEAD'], stdout=subprocess.PIPE, check=True).stdout.decode().strip()
    return base, source, messages, config


def _rel(path, root):
    return str(path.relative_to(root))


def test_run_checks_against_a_git_base(tmp_path, monkeypatch):
    """
    End to end: a source file that loses most of its keys and a translate run that dropped a language both fail.
    """
    base, source, messages, config = _git_repo_with_app(tmp_path, monkeypatch)
    (messages / 'es_419.json').unlink()

    source.write_text(_source(10))  # 30 of 40 keys removed
    (messages / 'ar.json').write_text(_source(10))  # es_419 missing

    files = [_rel(source, tmp_path), _rel(messages / 'ar.json', tmp_path)]
    errors = run_checks(files, base, str(config))

    assert len(errors) == 2
    assert '30 of 40 source keys (75%)' in errors[0]
    assert errors[1].endswith('missing translation files for es_419.')


def test_deleted_source_file_fails(tmp_path, monkeypatch):
    base, source, _, config = _git_repo_with_app(tmp_path, monkeypatch)
    source.unlink()

    errors = run_checks([_rel(source, tmp_path)], base, str(config))
    assert errors == [f'{_rel(source, tmp_path)}: all 40 source keys were removed.']


def test_deleted_language_file_fails_when_nothing_else_changed(tmp_path, monkeypatch):
    base, _, messages, config = _git_repo_with_app(tmp_path, monkeypatch)
    deleted = messages / 'ar.json'
    deleted.unlink()

    errors = run_checks([_rel(deleted, tmp_path)], base, str(config))
    assert errors == [f'{_rel(messages, tmp_path)}: missing translation files for ar.']


def test_unchanged_language_missing_new_keys_fails(tmp_path, monkeypatch):
    """
    A translate PR that changed every language but es_419: es_419.json isn't in the changed files and still fails.
    """
    base, source, messages, config = _git_repo_with_app(tmp_path, monkeypatch)
    source.write_text(_source(45))
    (messages / 'ar.json').write_text(_source(45))

    errors = run_checks([_rel(messages / 'ar.json', tmp_path)], base, str(config))
    assert errors == [f'{_rel(messages, tmp_path)}: translation files missing source keys: '
                      f'es_419 (5 of 45, first: key.40).']


def test_complete_translate_pr_passes(tmp_path, monkeypatch):
    base, source, messages, config = _git_repo_with_app(tmp_path, monkeypatch)
    source.write_text(_source(45))
    for lang in ('ar', 'es_419'):
        (messages / f'{lang}.json').write_text(_source(45))

    files = [_rel(source, tmp_path)] + [_rel(messages / f'{lang}.json', tmp_path) for lang in ('ar', 'es_419')]
    assert not run_checks(files, base, str(config))


def test_unknown_base_ref_fails_instead_of_treating_files_as_new(tmp_path, monkeypatch):
    _, source, _, config = _git_repo_with_app(tmp_path, monkeypatch)
    source.write_text(_source(1))  # 39 of 40 keys removed
    bad_ref = '0' * 40

    assert not base_ref_exists(bad_ref)
    errors = run_checks([_rel(source, tmp_path)], bad_ref, str(config))
    assert errors == [f'Base ref {bad_ref} was not found, so source files could not be compared. '
                      f'Fetch it before running this script.']


def test_wrong_branch_extraction_is_caught():
    """
    Re-extracting learner-dashboard from release-ulmo instead of frontend-base removed 36 of its 183 keys (19.7%).
    The largest real loss on main from June to December 2026 was 5%, so the 10% default sits between the two.
    """
    base = _source(183)
    new = json.dumps({f'key.{i}': f'String {i}' for i in range(36, 183)})
    assert '36 of 183 source keys (20%)' in check_source_key_loss('learner-dashboard.json', base, new)
    assert check_source_key_loss('frontend-plugins.json', _source(80),
                                 json.dumps({f'key.{i}': 's' for i in range(4, 80)})) is None
