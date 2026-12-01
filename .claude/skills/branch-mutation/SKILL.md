---
name: branch-mutation
description: Targeted mutation testing of the current git branch. Plants a handful of realistic, business-relevant bugs in the code the branch changed, runs the related unit tests, and reports which tests are missing (not a score). Use when asked whether a branch's tests really catch bugs, to find missing tests on a branch, or to "mutation test" / "plant bugs" in a branch. Not a replacement for Stryker-style mechanical mutation tools, and never uses them.
---

# Branch mutation check

Answer one question fast: **do this branch's unit tests catch realistic bugs
in what the branch changed?** A planted bug that turns a test red means that
test works. A bug that leaves everything green means a test is missing there.
The output is a **list of missing tests**, never a percentage.

Stack this is configured for (`config.json`): C# / .NET 10 with xUnit and
EF Core (SQLite in tests); frontend TypeScript with vitest, built by
`tsc` + esbuild. Selenium tests live in `tests/SpaceBooking.UiTests` and are
never run.

## Hard rules (no step may break them)

1. **Only code the branch changed gets a bug.** `mc.py` rejects any bug that
   does not touch a changed line of a mutable (or promoted) file.
2. **Every change happens only in the temporary copy.** Never edit, stage,
   stash, checkout or commit in the original repo. Write specs, draft
   tests and notes only in the run directory. `mc.py cleanup` checks the
   original repo is byte-for-byte as it was. The one exception is the last
   step: `mc.py apply-tests` adds the verified proposed tests to the repo
   as new, uncommitted files (it never overwrites or commits anything).

## Division of work

Deterministic work is the script: `scripts/mc.py` (Python 3.9+, stdlib only).
The model understands behaviour, designs bugs and triages. The bug design is
written to `spec.json` in the run directory; `mc.py run` reads only that
file, so the same spec can be re-run later without a model
(`mc.py replay --spec <spec.json>`).

Set once per session:

```sh
MC="python3 .claude/skills/branch-mutation/scripts/mc.py"
R=$($MC init)            # prints the run directory (~/Documents/branch-mutation-runs/...)
```

`--base <branch>` overrides the base (default `main`). Every later command
takes `--run $R`. Run them from the repo root.

## Steps (in this order)

### 1. Scope

```sh
$MC scope --run $R
```

Lists changed files and lines against the merge base with the base branch,
uncommitted and untracked changes included, in four groups: **mutable**;
**low_value** (data models, interfaces); **tests** (the branch's own);
**excluded** (migrations, generated code, `.resx` translations, build output).

Read each `constant candidates` line in the low-value files. A constant that
sets behaviour (a limit, a price, a deadline, a percentage) is promoted:

```sh
$MC promote --run $R --at src/.../OrderPolicy.cs:8 --reason "max items per order"
```

Do not promote plain model fields, enum values or names. If the script says
`NOTHING TO MUTATE` (exit 3), or there are no mutable files and nothing worth
promoting, stop and tell the user clearly: the branch changes no behaviour
code, so there is nothing to check.

### 2. Temporary copy

```sh
$MC workspace --run $R
```

One copy for the whole run, in the system temp dir: a local clone at HEAD
plus the uncommitted diff, untracked files, local config files
(`copy_local_config`) and `web/node_modules` (APFS clone on macOS). The
script checks the copy reproduces the uncommitted diff exactly.

### 3. Pick tests

```sh
$MC select-tests --run $R
```

Only unit tests related to the changed files: test classes that use a
changed type, directly or through helpers such as `TestServices`; vitest
files that import a changed module, directly or transitively; plus the
branch's own tests. Projects that reference Selenium/Playwright are skipped
and every dotnet filter carries `Category!=UI`. This same list is used in
steps 4 and 8. A file with no related test is a finding in itself (every bug
there survives).

### 4. Baseline

```sh
$MC baseline --run $R
```

Runs the selected tests with no bug and records the time. Exit 2 means red:
**stop completely**, show the failing tests, and explain that with a red
baseline every bug would look caught. Run cleanup (step 11) before stopping.

### 5. Understand the behaviour (model)

Read the diff (`git diff <merge_base>` from `$R/state.json`) and the changed
files. For each changed piece write **one business sentence**: what a user,
customer or operator can or cannot do. "A shipped order can't be edited",
not "added a condition". Then read the existing tests for those pieces and
note what each actually asserts (a test that runs the code but asserts
little does not protect it). Keep these notes in `$R/behaviours.md`.

### 6. Design bugs (model) -> `$R/spec.json`

- At least one bug per business sentence, and at least five in total.
- Each on a changed line (see `scope.json`), each a mistake a real developer
  would make (`>=` vs `>`, wrong variable, missing `await`/check, wrong
  rounding, wrong time zone, swapped arguments, wrong status, off-by-one,
  two steps done in the wrong order, a step left out),
  each with an effect a user would see.
- Aim at error paths too, not only the happy path: money, personal
  data (masking, messages, logs that leave the system), permissions, limits.
- Feature flags: try both directions, forced always on and forced always off.
- Frontend: one or two bugs at most; each needs a full build.
- `original` must be the exact current text of the line. Run
  `$MC check-spec --run $R`; an INVALID bug is cancelled (fix or drop it),
  and the file is never touched for it.

Spec format. A bug normally replaces one line; `replacement` may contain
`\n` for extra lines, and an empty string blanks the line. A bug may also
replace several consecutive lines: add `end_line` and give all of those
lines in `original`, joined with `\n` (at most 40 lines; at least one of
them must be a changed line):

```json
{"mutations": [
  {"id": "M1", "source": "primary",
   "file": "src/Shop/Services/ShippingCalculator.cs", "line": 20,
   "original": "if (order.TotalCents >= FreeShippingThresholdCents)",
   "replacement": "if (order.TotalCents > FreeShippingThresholdCents)",
   "behavior": "An order exactly at the threshold ships for free"},
  {"id": "M2", "source": "primary",
   "file": "src/Shop/Services/CheckoutService.cs", "line": 31, "end_line": 32,
   "original": "if (cart.Items.Count == 0)\n    throw new EmptyCartException();",
   "replacement": "",
   "behavior": "An empty cart cannot be checked out"}
]}
```

### 7. Second model

```sh
$MC second-model --run $R
```

Wait for this step to finish before step 8: both use the same copy, and
the script refuses to run them at the same time.

Calls Codex CLI (`second_model.command` in `config.json`) in a read-only
sandbox on the copy. It sees the diff and the allowed lines only, never the
first plan, and proposes at most five bugs. The script validates them into
`$R/second-model.json`. Add the useful ones to `spec.json` with
`"source": "second"`; drop out-of-scope ones, duplicates of your bugs and
trivial ones. If it reports `unavailable` or `failed`, carry on; the report
states it.

### 8. Run the bugs

```sh
$MC check-spec --run $R && $MC run --run $R
```

One at a time: apply in the copy, build, run the selected tests, restore the
file (checked by hash). Results go to `$R/results.json`:

- **KILLED**: a test went red; the test names and messages are recorded.
  Read each message. If the failure has nothing to do with the bug (flaky
  test, unrelated crash), `$MC rerun --run $R --id M3`; if it is unrelated
  again, `$MC mark --run $R --id M3 --status SURVIVED --reason "..."`.
  Entries with `suspect` (the test host crashed without naming a test) need
  the same review: a crash the bug itself causes (e.g. infinite recursion)
  is a real kill.
- **SURVIVED**: every test stayed green.
- **BUILD_ERROR**: the bug does not compile. Replace it with another bug on
  the same behaviour (new id) and run `$MC run --run $R` again (it only runs
  ids without a result).
- **TIMEOUT**: over 3x the baseline (min 20 s; override with
  `BRANCH_MUTATION_TIMEOUT_FACTOR`). Not retried. Not counted as caught;
  reported separately.
- **INVALID**: the spec entry is wrong (file, line, text, scope).

### 9. Triage survivors (model) -> `$R/triage.json`

Each SURVIVED bug is either a **gap** (missing test) or **ineffective**.
Ineffective only if one of these holds, with concrete evidence quoted:

- the path cannot be reached (quote the line that makes it unreachable);
- the behaviour is identical to the original (explain why, e.g. both
  branches return the same value);
- it only changes logging (audit logs do not count: they are behaviour);
- the database enforces the same rule (quote the constraint/index from
  the EF model configuration or the migration).

No evidence means it is a gap. For each gap write a small proposed test, as
a **new standalone file** in `$R/proposed/` (C#: a new class in
`namespace SpaceBooking.Tests` using `TestServices`; TS: a new
`*.test.ts`). Format:

```json
{"items": [
  {"mutation": "M4", "verdict": "gap",
   "behavior": "A coupon cannot be used after its expiry date",
   "risk": "Expired coupons keep giving discounts: direct revenue loss",
   "current_gap": "CouponTests only uses coupons that are still valid",
   "proposed_test": {"file": "<R>/proposed/ExpiredCouponTests.cs",
                     "dest": "tests/Shop.Tests/Proposed_M4.cs"}},
  {"mutation": "M6", "verdict": "ineffective",
   "evidence": "ShopDbContext.cs:41 HasIndex(c => c.Code).IsUnique() rejects the duplicate anyway"}
]}
```

### 10. Verify each proposed test

```sh
$MC verify-test --run $R --mutation M4 \
  --test-file $R/proposed/ExpiredCouponTests.cs --dest tests/SpaceBooking.Tests/Proposed_M4.cs
```

Inside the copy: the test must be green on the original code and red with its
bug. The file is removed from the copy afterwards. If not verified, read the
output, rewrite the test and verify again. If the second attempt still
fails, leave it: the report marks it **unverified**. Never weaken a test
just to make it pass on the original code; if it is red on the original, the
code may have a real bug, so say so.

### 11. Report and cleanup

```sh
$MC cleanup --run $R && $MC apply-tests --run $R && $MC report --run $R
```

Cleanup deletes the copy and confirms the original repo is unchanged (run
it even after an early stop). `apply-tests` then copies each **verified**
proposed test to its `dest` in the repo, uncommitted, removes the draft from
the run directory, and builds the test project once to check the new files
compile together. Unverified tests are not added; they stay in
`$R/proposed/`. It never overwrites an existing file. `report.md` opens with the list of missing
tests; each real gap has six parts: behaviour, risk, the planted bug, why
current tests miss it, the proposed test, and whether it was verified.
Timeouts, ineffective survivors (with evidence), caught bugs, build errors,
second-model status and the replay command follow.

Give the user the missing-tests list in the chat, the path to `report.md`,
the test files that were added to the repo, and the `rm` command
`apply-tests` printed to remove them again.

## Notes

- Paths, globs, stacks, timeout and the second-model command are in
  `config.json`; adjust them there rather than in the script.
- Runs are kept under `runs_dir` from `config.json` (now
  `~/Documents/branch-mutation-runs`); `BRANCH_MUTATION_RUNS` overrides it.
- Never use Stryker or other operator-based mutation tools for this.
