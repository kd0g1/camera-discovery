# Camera Discovery Engine

A Raspberry Pi-friendly catalogue and world map of cameras that public agencies openly list. It stores listing metadata only. It does not scan networks, guess credentials, record video, or access private or secured cameras.

## Install
```bash
git clone https://github.com/kd0g1/camera-discovery.git
cd camera-discovery
bash scripts/install.sh
./scripts/start.sh
```
Open `http://<PI-IP>:8000/map`. The first discovery run takes a few minutes. API docs are at `/docs`.

The app has no login, so keep it on your home network and do not forward its port to the internet.

To start it at boot, run `bash scripts/install-service.sh`.

## Upgrade from v1.2
Your `config.yaml` and `data/cameras.db` are kept. The database is upgraded in place on first start.

1. Stop the app and back up the whole folder: `cp -a ~/camera-discovery ~/camera-discovery-v1.2-backup`
2. Copy the v1.3 files over the existing folder.
3. In `config.yaml`, replace the `providers:` section with the one in `config.example.yaml`.
4. Run `./scripts/start.sh`, then open `/map`.

To go back, stop the app and restore the backup folder, including its database: v1.2 cannot write to an upgraded one.

## Sources
| Config key | Coverage | Terms |
|---|---|---|
| `livetrafficcam` | US states, at most 200 cameras per state | [Terms](https://livetrafficcam.com/terms/) |
| `caltrans` | California | [Conditions](https://dot.ca.gov/conditions-of-use) |
| `tfl` | London | [Terms](https://tfl.gov.uk/corporate/terms-and-conditions/transport-data-service) |
| `digitraffic` | Finland | [CC BY 4.0](https://www.digitraffic.fi/en/terms-of-service/) |
| `hong_kong` | Hong Kong | [Terms](https://data.gov.hk/en/terms-and-conditions) |
| `singapore` | Singapore | [Licence](https://data.gov.sg/open-data-licence) |
| `new_zealand` | New Zealand, off by default | [Read before enabling](https://nzta.govt.nz/traffic-and-travel-information/use-our-data/terms-of-use) |

You can also add your own catalogue under `sources:`. Its URL must be HTTPS and return JSON:
```yaml
sources:
  - name: "Example agency"
    catalogue_url: "https://cams.example.gov/list.json"
    allowed_hosts: ["cams.example.gov"]
```
```json
{"cameras":[{"name":"Example public camera","source_url":"https://cams.example.gov/camera/1","category":"traffic","country":"US","location":"Example City","latitude":42.0,"longitude":-71.0}]}
```
Only add listings that the provider explicitly publishes for public use.

## Status values
- `online`, `stale`, `offline`: as reported by the provider, or by a HEAD request for your own catalogues.
- `unknown`: the provider does not report status.
- `removed`: no longer in the provider's listing. Hidden unless you ask for `status=removed`.

## API
- `GET /map/cameras`: GeoJSON of all mapped cameras
- `GET /cameras`, `/cameras/online`, `/cameras/{camera_id}`
- `GET /cameras/nearby?latitude=42.36&longitude=-71.06&radius_miles=25`
- `GET /sources`, `/stats`, `/health`

`/cameras`, `/cameras/nearby` and `/map/cameras` accept `country`, `category`, `status` and `source` filters.

## Tests
```bash
.venv/bin/pip install pytest && .venv/bin/python -m pytest
```
The map uses Leaflet and Leaflet.markercluster (bundled in `web/vendor`) with OpenStreetMap tiles, which need an internet connection.
