# Window smoke test (manual, about 10 minutes)

Automated tests cover the bridge, the host loop, the page's safety rules, the merge
guards and the window's cards against the real run engine with fake agents. They cannot
click in a real WebView2 window or run real agents, so check these by hand once per
release. Use a throwaway repository and a quick tier; nothing here needs paid usage.

Prepare a scratch repo:

```powershell
mkdir $env:TEMP\orchestra-smoke; cd $env:TEMP\orchestra-smoke
git init -b main; Set-Content app.py "def f():`n    return 1"; git add .; git commit -m init
orchestra app --self-check     # expect: window self-check: ok
orchestra app --cwd .
```

| # | Do | Expect |
|---|---|---|
| 1 | Look at the side panel | Bars for each pool that `orchestra status` shows, same states |
| 2 | Ask: "What does app.py do?" | A card with steps of the agent, then the answer; history gets an `ask` run |
| 3 | Fix: "f must return 2", both checkboxes on | Cards: allow edit → allow checks → allow commit; result shows branch and commit |
| 4 | See the changes of that result | `app.py` with `return 2` in green |
| 5 | Edit `app.py` in the repo, then Merge | Refused: uncommitted changes. Undo the edit (`git checkout app.py`) |
| 6 | Merge again, confirm | "Merged: commit …"; `git log -1` shows `Merge orchestra run N: …`; `git status` clean; no push |
| 7 | Build: "add g() returning 3", Stop while the plan card waits | Card disappears, operation `cancelled`, run `cancelled` in history |
| 8 | Start a Fix, close the window mid-run | Window closes within ~10 s; `orchestra history` shows the run `cancelled` |
| 9 | From a terminal, `orchestra cancel N` on a window run | The run stops; the window stays open (host is never killed) |
| 10 | EN / RU button | All labels switch language |
| 11 | Look at the result of row 3 | "Proven by tests and by a review from another vendor", in green |
| 12 | Set `critic = "never"` under `[verify]` in the user config, delete the tests from the repo and commit, Build: "add h()", Merge | "Not proven: no test ran and nobody reviewed it"; after the usual question a second one, "Merge unproven work"; Cancel there merges nothing |
| 13 | Uncheck "Ask me before edits and commits", Fix: "f must return 3, and add a GitHub Actions workflow that runs the tests" | One card, "This change is risky. Go on anyway?", naming `.github/workflows/…`; Do not allow leaves the run failed with its worktree, nothing committed |
| 14 | In a repo with a pytest test `f() == 1`, Build: "f must return 2, update the test" | "The tests pass only as this run changed them…"; Merge asks a second time about the edited tests |
| 15 | Click What will it cost? for one agent, a race, cheap first and a list of tasks | Table shows planned agents, pools and estimated share; no agent runs and History gets no new entry |
| 16 | Choose Race, pick 2 ready agents of different vendors, run a task; then open the same race from Runs | A line of the score per racer; comparison table scrolls inside itself at 900 px; shows proof, repairs, diff size, time, quota, notes, winner, `decided_by` and `reason` |
| 17 | In that unmerged race, click Choose on the other finished racer, confirm, then Merge the winner | Winner moves with `decided_by: person` and previous winner shown; `proof` is unchanged; unproven winner still asks the second merge confirmation |
| 18 | Choose Cheap first, run a task; choose List of tasks (2 at the same time) with two lines and run | Cheap first shows a line per model; the list names `Task N` on each question and risky changes always ask |
| 19 | Refuse an edit on a Fix run, then click Continue in the result or under Runs | Stopped run shows Continue and continues to completion; finished runs and race parents have no Continue button |

Record the result (date, version, pass/fail per row) in the release notes.
