# Repository agent notes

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

## When working on optimizations(Performance, Speed, RAM, and other resources) take the following into account:

An opportunity is a proposed experiment/trial/way/path/branch/proposal to work on that is believed to have a possibility to improve the targeted metrics.

### 1. Methodology

Our methodology is to go step by step. Take the first opportunity and work on it first. Do not skip to the second opportunity before finishing the first one.

### 2. Baseline and Warm-up

When working on a single opportunity, test it on a single question first. Select an appropriate question and experiment with it in isolation.

Always start by establishing your baselines if they don't exist. Be careful with the warm-up because if the models are not warmed up, you might get different execution times. This is not about caching, but about running the model and making it ready to receive the first question and have the same overhead for all the subsequent questions.

### 3. Experimentation

- Take the first question, run it, and establish the baseline.
- Make the change and run it again, paying attention to the warm-up.
- Compare the results.

A successful experiment means that correctness has not taken a significant hit and latency(or whatever the target metric) has decreased. Sometimes, differences in results could be due to random variations, in that case you can repeat the experiments.

### 4. Gradual Dataset Expansion

If correctness is fine and latency(targeted metric) has improved, you can gradually expand your dataset:

- Select another question, establish its baseline, repeat the same process, and check the results.
- If it is still successful, expand your question set to four or five questions.
- If the results are still good, run the experiment on the entire `QA.csv`(or the approppriate) dataset.

Record your results at every step, in /docs/ directory unless otherwise specified.

### 5. Combining Successful Opportunities

After working through a couple of opportunities, if you find that two or more opportunities can be adopted, you can also test them in combination by following the same strategy. To see their combined effect.

Before making any changes, establish your baseline. Then, combine the adopted changes, run the experiment again, and check the results.

Correctness should not take a hit, and latency(target metric) should improve.

### 6. Additional Metrics

We have many other metrics at your disposal. You can also use them to assess the overall health of your experiments.

With that, always ask any questions you might have and get ready to start.

### 7. Tracing

All metrics and experiments should be registered with LangFuse.

### 8. Prompts and Cheating in Pipeline

Do not cheat.
Do not inject prompts into the pipeline if they are not generalizable to different corpora.
All the changes should be question-agnostic, and corpus-agnostic. We can solve a problem for a specific question, but the solution shouldn't be injecting an answer to the prompt to directly answer that question. Because the prompts and the general system in this pipeline meant to be used by different corpora.