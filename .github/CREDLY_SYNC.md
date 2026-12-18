# Credly synchronization

The workflow `.github/workflows/credly-sync.yml` runs every six hours and can also be started manually from the Actions tab. It uses Python's standard library to read the public Credly profile's JSON badge feed, fetch every reported page and download the badge images. The feed is an unofficial public endpoint; a change to Credly's response may require updating the script.

The generated `assets/credly/badges.json` records the public metadata and the associated content-addressed image paths. The script updates only the Certifications & credentials README section and its generated assets. Content-addressed image and summary filenames prevent GitHub's image proxy from serving an older image after its content changes. The workflow commits only when the generated snapshot or the active count changes.

Badge expiry dates are treated as active through the end of their UTC calendar day. Expired badges stay in the gallery. If a previously synchronized badge disappears, pagination is inconsistent, metadata is incomplete, an image fails to download, or Credly is unavailable, the job fails without committing the incomplete snapshot. Review the Actions log; if a badge was intentionally removed from the public profile, remove its entry from `assets/credly/badges.json` in a reviewed commit and rerun the workflow.

For local tests, run `python3 -m unittest discover -s .github/scripts -p 'test_*.py'`. To synchronize manually where Credly is reachable, run `python3 .github/scripts/sync_credly.py` from the repository root. No Credly account credentials are needed; the workflow uses GitHub's built-in token only to commit its changes.
