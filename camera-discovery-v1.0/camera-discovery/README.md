# Camera Discovery Engine

A Raspberry Pi-friendly metadata catalogue for explicitly public camera listings. It does not record video, scan IP ranges, guess credentials, or access private cameras.

## Install
```bash
git clone https://github.com/YOUR-USERNAME/camera-discovery.git
cd camera-discovery
chmod +x scripts/*.sh
./scripts/install.sh
```
Review and edit `config.yaml`, adding trusted sources that explicitly publish public camera listings. Then run `./scripts/start.sh`.

API docs: `http://<PI-IP>:8000/docs`

## Source format
Each configured catalogue URL must return JSON:
```json
{"cameras":[{"name":"Example public camera","source_url":"https://cams.example.gov/camera/1","stream_url":"https://video.example.gov/cam/1.m3u8","category":"traffic","country":"US","location":"Example City","latitude":42.0,"longitude":-71.0,"description":"Official public listing"}]}
```
`stream_url` is optional. Include only feeds the provider explicitly publishes for public viewing. Add exact hostnames to that source's `allowed_hosts`.

The program stores metadata in SQLite, resolves public DNS addresses, and performs HEAD-only checks against the listing page. It never downloads the video stream. Discovery defaults to every 6 hours.

## API
- `GET /health`
- `GET /cameras`
- `GET /cameras/online`
- `GET /cameras/{camera_id}`
- `GET /stats`

## Safeguards
Only configured catalogue URLs are fetched; URLs must use HTTPS and match exact host allowlists. No port/IP-range scanning, authentication attempts, stream recording, or private-address access. Review source terms, rate limits, privacy rules, and takedown requests.
