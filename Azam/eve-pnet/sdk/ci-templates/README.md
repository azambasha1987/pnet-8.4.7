# PNetLab CI/CD Templates (v2.1.4-8.4.7)

Turnkey GitHub Actions and GitLab CI pipelines powered by scoped **PATs v2** (`ci-runner` preset) and the static `pnetctl` CLI:

1. **Secret Scan** — detects accidental commits of `pnl_pat_*` tokens using `overlays/gitleaks-pnetlab.toml`.
2. **KSM-Aware Sizing Gate** — fails fast if the lab exceeds available Master/Satellite RAM.
3. **Validation + JUnit XML** — runs `pnetctl validate -spec "$LAB_SPEC" -junit-file junit-pnetlab.xml`.
4. **Failure Artifacts** — collects JUnit XML, `.pcap` captures, and console logs even on failure.
5. **Guaranteed Teardown** — cleans up ephemeral session state under `if: always()` / `when: always`.

Copy `github-actions-pnetlab-ci.yml` to `.github/workflows/` or include `gitlab-ci-pnetlab.yml` in `.gitlab-ci.yml`, and store your scoped PAT v2 in `PNETLAB_TOKEN`.
