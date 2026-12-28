# Repo Setup Checker

Repo Setup Checker is a small Python command-line tool that reads `package.json`, `requirements.txt`, `.nvmrc`, and `.env.example` in a cloned project. It reports missing setup items, shows checks that passed, and adds notes for things it could not fully check. It uses only Python's standard library and never prints secret values or credentials from URLs.

Requires Python 3.9 or newer.

## Who it helps

It helps people joining open source projects get a quick view of what they may need to install or configure before contributing.

## Run it

From this folder, pass the path to a cloned repository:

```bash
python3 check_repo.py /path/to/cloned-repo
```

Try the included sample:

```bash
python3 check_repo.py sample-repo
```

## Run the tests

From this folder:

```bash
python3 -m unittest -v test_check_repo
```

## Example output

This is the checker output from the Express repository, with its local temporary path replaced by `/path/to/express`:

```text
Repo: /path/to/express

Missing:
  npm packages (run npm install)

OK:
  Node.js v26.13.1 meets >= 18
```

## Limits

- It reads only `package.json`, `requirements.txt`, `.nvmrc`, and `.env.example`.
- For Node, it checks `.nvmrc` and simple `package.json` `engines.node` ranges such as `20`, `20.11`, `>=18`, `^20`, `18.x`, and `>=18 <23`. Bare versions match that major or major/minor series. More complex ranges get a note rather than a guessed answer.
- Partial `.nvmrc` values such as `20.11` match the installed major and minor version. `lts/*` is treated as satisfied when Node is installed; the tool does not resolve the current LTS release.
- If `node_modules` is absent, it reports that npm packages need installing. If it exists, it checks whether declared package directories exist. It does not check npm itself or validate installed package versions.
- Python requirements are checked against the Python environment running this tool, not the repo's virtual environment. Requirements option lines and URL lines are skipped with generic notes.
- Environment variable names are checked against the current process environment and keys in the repo's `.env` file. Values are never printed.
