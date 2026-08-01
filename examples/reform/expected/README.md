# Expected output for the Reform example

`shot_summary.json` is a golden file: the structural summary the **mock** planner must produce
from `examples/reform/input/script.md` with `examples/reform/config/channel.yaml`.

It is asserted by `tests/integration/test_reform_example.py`. It deliberately records only the
structure — shot ids, sequence, asset type, source strategy, characters and segment links — not
the prompt text or the timings, so that prompt wording can be improved without churning the
fixture while a change in *planning behaviour* still fails loudly.

Regenerate it after an intentional planner change:

```
uv run python -m tests.tools.regenerate_reform_expectation
```

Full artifacts (`shot_manifest.json`, `shot_list.csv`, `review.html`, `edit_plan.html`) are not
checked in; they are produced under `projects/reform/` by:

```
uv run tarih-video-factory build reform --text-provider mock --image-provider mock
```
