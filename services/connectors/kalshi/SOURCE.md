# Kalshi source and handoff

Imported from `SyMoNSaYsLLC/kalshi-bridge` at `e05e58e9675369078c12c738907c8d429170632c` into Studio, based on `966b1b16085410d9775573b082738d96f574f0ab`. Garrett McDonald’s MIT notice accompanies the bridge. [Source commit](https://github.com/SyMoNSaYsLLC/kalshi-bridge/commit/e05e58e9675369078c12c738907c8d429170632c) · [License](legal/LICENSE)

The **Create a plugin** agent completed its handoff before integration. Its checkout was `C:\Users\google\OneDrive\Projects\Providers\Codex\2026-12-01\plugin-creator-plugin-plugin-connector-1p\work\kalshi-bridge`, branch `main`, at the commit above. All tracked files were clean. The five additional files below had Git status `??`. Digests refer to the original Windows files before adaptation.

| Source path | Integrated file | Original SHA-256 |
| --- | --- | --- |
| `bridge/windows_service.py` | [Service entry point](bridge/windows_service.py) | `78b1e91e4c0c385eb245f84ffd650432758113f89a5ad27704ba30536a257ed5` |
| `deploy/windows/Caddyfile` | [Caddy configuration](../../../deploy/windows/kalshi/Caddyfile) | `a0db9f4e65e94843830661d950c383b4de39089031ea43e453fefa33c684e6e0` |
| `deploy/windows/KalshiBridgeService.xml` | [Bridge service](../../../deploy/windows/kalshi/KalshiBridgeService.xml) | `713a9a0610b7e52f4ed5e74e764ec3ac8bf78594464962265fecfa9a463bf91c` |
| `deploy/windows/KalshiCaddyService.xml` | [Caddy service](../../../deploy/windows/kalshi/KalshiCaddyService.xml) | `6a11d3cc668775cb91c30ceef404019b4d229c915be2e46f60c26f200c319d00` |
| `deploy/windows/verify_local.py` | [Loopback check](../../../deploy/windows/kalshi/verify_local.py) | `a9b9f2a2957699c6fc61e3ec881e4c5f1407c19fe96ff053ad532cd914e8377c` |

The OAuth implementation, retained pre-OAuth modules, MIT license and three original unit-test modules come from that commit. Integration adds a path mapping for the revocation endpoint already advertised by OAuth discovery. The bridge workflow moved to the Studio repository’s [workflow directory](../../../.github/workflows/kalshi-bridge-tests.yml) and runs from the service directory. The Windows deployment documentation and path configuration reflect the integrated layout. Studio’s [connector client](../README.md) runs in the Studio backend.

At handoff, neither `KalshiBridge` nor `KalshiCaddy` was registered with the Windows Service Control Manager. The original templates specified `C:\ProgramData\KalshiBridge\app` for the bridge and `C:\ProgramData\KalshiBridge` for Caddy. These were proposed working directories. Caddy and WinSW staging remains outside Git. The [Windows deployment proposal](../../../deploy/windows/kalshi/README.md) describes activation and rollback.
