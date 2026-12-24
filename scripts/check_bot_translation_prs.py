"""
Extra checks for pull requests opened by the translation bots (branches named automated/*).

These are the checks a reviewer would otherwise do by hand before approving a bot PR:

- source key loss: a translations/**/transifex_input.json file must not lose more than --max-loss (default 10%)
  of the message keys it has on the base branch. A big drop usually means extraction ran against the wrong
  branch or a half-built app, and merging it would delete those strings' translations downstream.
  Files with fewer than --min-keys keys on the base branch are only checked for becoming empty.

- complete languages: every messages directory with a changed translation file must have a file for every
  language in .github/translations-config.json, so a translate run can't silently drop a language.

Missing keys inside translated files and ICU/placeholder mismatches are checked by validate_translation_files.py
(--error-missing-keys and formatjs --structural-equality).

Usage:
    python scripts/check_bot_translation_prs.py --base-ref <sha> <changed files...>
"""

import argparse
import json
import os
import subprocess
import sys
from typing import Iterable, List, Optional, Set

SOURCE_FILE_NAME = 'transifex_input.json'


def message_keys(text: str) -> Set[str]:
    """
    Return the message ids in a JSON source or translation file.
    """
    data = json.loads(text) if text.strip() else {}
    return set(data.keys())


def check_source_key_loss(path: str, base_text: Optional[str], new_text: str,
                          max_loss: float = 0.1, min_keys: int = 10) -> Optional[str]:
    """
    Return an error message if the source file at `path` lost too many keys compared with the base branch.

    A file that doesn't exist on the base branch (a newly added app) is never an error.
    """
    if base_text is None:
        return None

    base_keys = message_keys(base_text)
    new_keys = message_keys(new_text)
    removed = base_keys - new_keys

    if base_keys and not new_keys:
        return f'{path}: all {len(base_keys)} source keys were removed.'

    if len(base_keys) < min_keys:
        return None

    loss = len(removed) / len(base_keys)
    if loss > max_loss:
        sample = ', '.join(sorted(removed)[:5])
        return (
            f'{path}: {len(removed)} of {len(base_keys)} source keys ({loss:.0%}) were removed, '
            f'more than the {max_loss:.0%} allowed for a bot pull request. First removed: {sample}'
        )
    return None


def check_language_completeness(messages_dirs: Iterable[str], languages: Iterable[str]) -> List[str]:
    """
    Return an error for each messages directory that is missing a file for any configured language.
    """
    errors = []
    languages = sorted(set(languages))
    for messages_dir in sorted(set(messages_dirs)):
        missing = [lang for lang in languages if not os.path.exists(os.path.join(messages_dir, f'{lang}.json'))]
        if missing:
            errors.append(f'{messages_dir}: missing translation files for {", ".join(missing)}.')
    return errors


def configured_languages(config_path: str) -> List[str]:
    """
    Return the repository language codes (e.g. es_419) from translations-config.json.
    """
    with open(config_path, encoding='utf-8') as config_file:
        config = json.load(config_file)
    return [language['repoLang'] for language in config['languages']]


def git_show(base_ref: str, path: str) -> Optional[str]:
    """
    Return the file's contents on base_ref, or None if it doesn't exist there.
    """
    completed = subprocess.run(
        ['git', 'show', f'{base_ref}:{path}'],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if completed.returncode != 0:
        return None
    return completed.stdout.decode('utf-8')


def run_checks(files: Iterable[str], base_ref: str, config_path: str,
               max_loss: float = 0.1, min_keys: int = 10) -> List[str]:
    """
    Run every check on the changed files and return all errors.
    """
    errors = []
    messages_dirs = []

    for path in files:
        if not path.endswith('.json') or not os.path.exists(path):
            continue
        if os.path.basename(path) == SOURCE_FILE_NAME:
            with open(path, encoding='utf-8') as new_file:
                error = check_source_key_loss(path, git_show(base_ref, path), new_file.read(), max_loss, min_keys)
            if error:
                errors.append(error)
        elif os.path.basename(os.path.dirname(path)) == 'messages':
            messages_dirs.append(os.path.dirname(path))

    errors.extend(check_language_completeness(messages_dirs, configured_languages(config_path)))
    return errors


def main():  # pragma: no cover
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--base-ref', required=True, help='Base commit to compare source files with.')
    parser.add_argument('--config', default='.github/translations-config.json')
    parser.add_argument('--max-loss', type=float, default=0.1,
                        help='Largest share of a source file\'s keys a bot PR may remove (default 0.1).')
    parser.add_argument('--min-keys', type=int, default=10,
                        help='Source files with fewer keys than this are only checked for becoming empty.')
    parser.add_argument('files', nargs='*')
    args = parser.parse_args()

    errors = run_checks(args.files, args.base_ref, args.config, args.max_loss, args.min_keys)
    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        sys.exit(1)
    print(f'Bot pull request checks passed for {len(args.files)} changed files.')


if __name__ == '__main__':
    main()  # pragma: no cover
