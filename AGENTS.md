# Repository agent notes

All implementations should be corpus agnostic.
We should be able to plug in different corpora to the same pipeline, and it should work the same.

## One-off app containers

Run repository commands from the repository root. The app image does not install `git`, but experiment manifests call it to record the source tree. A bind-mounted worktree also needs a Git safe-directory setting inside the container. Include both from the start when running a one-off app container:

```bash
docker compose run --no-deps --rm -T \
  -v "$PWD:/workspace" \
  -v "$(command -v git):/usr/local/bin/git:ro" \
  -w /workspace \
  -e GIT_CONFIG_COUNT=1 \
  -e GIT_CONFIG_KEY_0=safe.directory \
  -e GIT_CONFIG_VALUE_0=/workspace \
  app python -m app.experiments --dataset set3 --pipeline v2.19 --item-id ITEM_ID
```

Replace the command after `app` as needed. This runs in a separate container and leaves the live app container untouched. Do not omit the Git mount or safe-directory variables for experiment runs; either omission causes the run to fail before answering a question.

## Pipeline diagrams

Include the represented pipeline version as a visible signature in every diagram that depicts a pipeline. Keep that signature aligned with the pipeline catalog (`pipelines.md`) when updating or recreating the diagram.

## Index Visualization home page

Show only navigation links to available visualizations on the home page. Omit headings, descriptions, and placeholders for future indexes.

## Specific Instructions For Google Models When Chatting With Developers

Always use short answers. Never answer more than 1 line unless otherwise specified. If the user asks for elaborate answer or for an extension, then you can use normal answering format.

Always use human language in chat answers, make it understandable, concise, clear and brief.

Always use table format to list multiple entities when forming an answer, unless otherwise prompted.

## Specific Instructions For OpenAI Models When Chatting With Developers

Do not obfuscate the file paths by expressing them as clickable items. Right window file viewer is not a preferred option to interact. Instead, give the relative file path if the file is in the current directory. If it is not in the current directory, give the full path of the file to let user know which file you are talking about.

## Pipeline Prompt Instructions For the Texts Used in Pipeline Related Tasks

Do not use corpus-specific words/terms/names in pipeline prompts.
Use generalizable, corpus-agnostic wording.

When working on optimizations(Performance, Speed, RAM, and other resources) check @EXPERIMENTING.md