# Applying this review build to the existing Git project

The ZIP contains a complete clean source snapshot under NetQ-Check/ plus a Git bundle containing the review commit, based on e04396a (Phase 4). The original ZIP and local source are not changed. Private databases, authentication secrets, uploads, node_modules, nested backups, and the original Git metadata are excluded.

## Safest path to the review branch
1. Extract the ZIP somewhere outside the existing project.
2. Open the original project's terminal. Check `git status`. Save/back up unsaved changes (including unfinished Phase 5 edits). Do not use reset --hard, clean, force push, or overwrite private data.
3. If your original project still has modified tracked files, commit them to a separate local backup branch or stash them including untracked files before switching.
4. Fetch the supplied bundle into the original repository, replacing the quoted path with the actual extracted bundle path:

```powershell
git fetch "C:\path\to\NetQ-Check-review.bundle" refs/heads/review/netq-completion:refs/heads/review/netq-completion
git switch review/netq-completion
npm ci
```

The review branch already includes the Phase 5 edits captured in the supplied ZIP. Do not apply the stash onto it automatically; compare differences first. See COMPLETION.md for setup and tests.

5. When you have verified the source and Render branch settings, publish this review branch only:

```powershell
git push -u origin review/netq-completion
```

Then open a pull request targeting deploy/render-production; wait for CI and confirm the intended storage mode before merging (the Free demo has ephemeral storage and cannot guarantee archival retention). A production merge/deploy may trigger service replacement, so perform it only once ready.

Alternatively run the clean source folder directly as a standalone copy; it has no Git remote and no private database.
