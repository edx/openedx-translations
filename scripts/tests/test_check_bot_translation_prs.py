"""
Tests for the check_bot_translation_prs.py script.
"""

import json
import subprocess

from ..check_bot_translation_prs import (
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


def test_run_checks_against_a_git_base(tmp_path, monkeypatch):
    """
    End to end: a source file that loses most of its keys and a translate run that dropped a language both fail.
    """
    monkeypatch.chdir(tmp_path)
    subprocess.run(['git', 'init', '-q'], check=True)
    subprocess.run(['git', 'config', 'user.email', 'test@example.com'], check=True)
    subprocess.run(['git', 'config', 'user.name', 'Test'], check=True)

    source = tmp_path / 'translations' / 'app' / 'src' / 'i18n' / 'transifex_input.json'
    messages = source.parent / 'messages'
    messages.mkdir(parents=True)
    source.write_text(_source(40))
    config = tmp_path / 'config.json'
    config.write_text(json.dumps({'languages': [{'repoLang': 'ar'}, {'repoLang': 'es_419'}]}))
    subprocess.run(['git', 'add', '-A'], check=True)
    subprocess.run(['git', 'commit', '-q', '-m', 'base'], check=True)
    base = subprocess.run(['git', 'rev-parse', 'HEAD'], stdout=subprocess.PIPE, check=True).stdout.decode().strip()

    source.write_text(_source(10))  # 30 of 40 keys removed
    (messages / 'ar.json').write_text('{}')  # es_419 missing

    files = [str(source.relative_to(tmp_path)), str((messages / 'ar.json').relative_to(tmp_path))]
    errors = run_checks(files, base, str(config))

    assert len(errors) == 2
    assert '30 of 40 source keys (75%)' in errors[0]
    assert errors[1].endswith('missing translation files for es_419.')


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
