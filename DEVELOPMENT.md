# Development Workflow

## One-time setup

```bash
tools/setup-dev.sh
```

This configures the clone to use the versioned hook in `.githooks/`.

## Every commit

1. Add a Markdown file under `prompts/` containing the prompt for the change.
2. Stage the prompt and implementation files.
3. Commit normally.

The pre-commit hook rejects commits without a staged prompt file.
