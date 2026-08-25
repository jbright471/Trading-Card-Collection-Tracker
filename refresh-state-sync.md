# Scheduled Refresh State Synchronization

## Goal
Make scheduled CLI refreshes publish a complete dashboard-visible snapshot after any prior web refresh.

## Tasks
- [x] Add a storage synchronization boundary for legacy scheduled results. → Verify canonical state contains refreshed cards, totals, timestamps, and stale failures.
- [x] Publish scheduled refresh completion status from `tcg.main`. → Verify dashboard freshness and latest-refresh metadata change.
- [x] Add an end-to-end regression covering web-state precedence, wishlist cache, and Excel availability. → Verify dashboard context reflects the scheduled run.
- [x] Pass documented alert/history settings through Compose and `.env.example`. → Verify Compose contains every documented setting and default.
- [x] Run the full test suite, lint, and security checks. → Verify all configured quality gates pass.

## Done When
- [x] A CLI run after a web refresh updates cards, totals, freshness, wishlist, and Excel download availability without deleting compatibility caches.
- [x] Regression and configuration tests pass.
