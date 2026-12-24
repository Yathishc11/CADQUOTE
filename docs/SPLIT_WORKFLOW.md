# Working in two places without losing a push

Use this whenever work is split between two Claude sessions or machines (for example, logic in one,
installs and CAM tooling in the other). The rule that makes it safe: **git is the only thing that travels.**
If it is not committed and pushed, the other side does not have it.

## Setup, once

- Shared remote: the main repository (`upstream` today). Push your branches to it directly; a fork is no longer needed.
- Never push to `main`. Work on branches; merge through a pull request.
- One branch per side, never the same branch in both places at once. Example:
  `feature/cutting-model-phase1` (logic side) and `feature/cam-toolpath` (install/CAM side).
- Files outside the repository are NOT covered (scratch scripts, reference PDFs, local `.env`, calibrated config
  files that are git-ignored). Copy those by hand if the other side needs them.

## Before you leave a side (every time)

1. See what is uncommitted:
   `git status --short` should print nothing. If it prints files, commit them (`git add <files>`, `git commit`).
   Also check `git stash list` is empty; stashed work is invisible to the other side.
2. Find every commit that exists only on this machine, on ANY branch:
   `git log --branches --not --remotes --oneline`
   It must print nothing. Any line it prints is an unpushed commit.
3. Push each branch it names: `git push -u upstream <branch>`.
4. Confirm: run step 2 again. Empty means nothing is unpushed.
5. Write the next step into the handoff note (`docs/HANDOFF_CUTTING_MODEL.md`) or the pull request description,
   then commit and push that too.

## When you arrive on the other side

1. `git fetch --all --prune`
2. Branch from the latest shared work, or continue your own branch:
   `git switch <branch>` then `git pull --ff-only`. If it refuses (not fast-forward), stop and ask; do not force.
3. Run the tests before changing anything:
   `cd backend && python3 -m unittest tests.test_cutting tests.test_calibration tests.test_phase23`
4. Work, commit often, and repeat the "before you leave" steps.

## Bringing the two sides together

1. Push both branches.
2. Open a pull request from each branch (base: `main`, or base: the other side's branch if one needs the other).
3. Merge one, then `git fetch`, update the other (`git merge upstream/main` on that branch), re-run the tests, merge it.
4. Do not rewrite shared history: no `git push --force`, no rebasing a pushed branch.

## Quick check, any time

`git fetch --all && git branch -vv` shows every branch with `[ahead N]` or `[behind N]` against its remote.
Anything marked ahead has unpushed commits.
