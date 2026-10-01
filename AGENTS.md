# Instructions for AI coding agents (and humans) working on KEEL

**Read this before making any commit or push.**

Two people work on this repository with different visions for KEEL: **Clemen Chan** and **Ben Shi**. Each has a personal branch so that either person's changes can be kept, compared, or dropped without affecting the other.

## Branches

| Branch | Owner | Who may push |
|---|---|---|
| `main` | Shared baseline | Nobody pushes directly. Changes arrive only through a pull request that **both** Clemen and Ben approve. |
| `clemen-edits` | Clemen Chan | Clemen (and agents working for Clemen) only |
| `ben-edits` | Ben Shi | Ben (and agents working for Ben) only |

Both personal branches start from `main` as of tag `v8` (commit `9177b01`, the last version both people had) plus the commit that added these rules.

## Rules for agents

1. **Work out whose session this is** before committing. Check `git config user.name` and the GitHub account (`gh api user --jq .login`). Clemen is `CChan-1014`; Ben is `Bennnsldkjf`. If it is still unclear, **ask the user**. Do not guess.
2. **Commit and push only to that person's branch:**
   ```sh
   git fetch origin
   git switch ben-edits          # or clemen-edits
   git pull --ff-only origin ben-edits
   # ...make changes, run ./check.sh...
   git push origin ben-edits
   ```
3. **Never push to `main`.** Never push to the other person's branch. Never force-push (`--force`, `--force-with-lease`) or delete a branch or tag without the owner's explicit say-so.
4. **Never merge the other person's branch into yours on your own initiative.** Bring in the other person's work only when your user asks, and then only the specific commits they choose (`git cherry-pick <sha>`) or a merge they request.
5. **Proposing a change for `main`:** open a pull request from your branch into `main` (`gh pr create --base main --head ben-edits`) and describe what changed and why. Do not merge it yourself; both people must approve.
6. **Tag releases on your own branch** with your prefix, e.g. `ben-v9` or `clemen-v5.3`, so anyone can return to any version.
7. Run `./check.sh` (tests plus TypeScript build) before every push. Do not commit `.venv/`, `web/node_modules/`, `web/dist/` or the local `data/` folder.

## Going back to an earlier version

- See what differs between the two visions: `git diff clemen-edits ben-edits` or `git log --oneline main..ben-edits`.
- Run someone's version locally: `git switch ben-edits` (or `clemen-edits`, or `git switch --detach v8`), then `./start.sh`.
- Undo a specific commit on your own branch without rewriting history: `git revert <sha>`, then push.
- `main` and the `v8` tag always remain as the shared fallback.
