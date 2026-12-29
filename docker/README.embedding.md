# Evidence Lab embedding server

A small server that turns text into embeddings (lists of numbers that capture meaning) for Evidence Lab's document pipeline. It runs one [sentence-transformers](https://www.sbert.net/) model on the CPU.

It answers the same requests as [infinity](https://github.com/michaelfeil/infinity), and takes the same `INFINITY_*` settings and start command, so it replaces infinity without other changes. Evidence Lab moved off infinity because infinity can't run on the releases of its packages that fix their security advisories.

- **Source:** [`docker/embedding/`](https://github.com/dividor/evidencelab/tree/main/docker/embedding) in https://github.com/dividor/evidencelab
- **Main image and setup guide:** [`astrobagel/evidencelab`](https://hub.docker.com/r/astrobagel/evidencelab)
- **Mirror without Docker Hub pull limits:** `ghcr.io/dividor/evidencelab-embedding`

## Tags

This image has the same tags as `astrobagel/evidencelab`: `X.Y.Z`, `X.Y`, `latest`, `X.Y.Z-rc.N`, `main` and `sha-<commit>`. Run it at the same tag as the main image. Every tag covers `linux/amd64` and `linux/arm64`. The first release with this image is the one after v1.6.12.

## Running it

Evidence Lab's compose files and cloud deployments start it for you. To run it on its own:

```bash
docker run -d -p 127.0.0.1:7997:7997 \
  -e INFINITY_MODEL_ID=intfloat/multilingual-e5-large \
  -v embedding-models:/app/.cache/huggingface \
  astrobagel/evidencelab-embedding:<tag>
```

| Setting | What it does | Default |
|---|---|---|
| `INFINITY_MODEL_ID` | The Hugging Face model to load. It is downloaded on first start | required |
| `INFINITY_PORT` | The port to listen on | `7997` |
| `INFINITY_BATCH_SIZE` | How many texts to embed at once | `32` |
| `INFINITY_HOST` | The address to listen on inside the container | `0.0.0.0`, set in the image |

Mount a volume at `/app/.cache/huggingface` so the model is downloaded only once. The server runs as user 1000, so the volume must be writable by that user.

It answers `POST /embeddings` (infinity's request and response format), `GET /models` and `GET /health`. It has no sign-in, so publish its port only where Evidence Lab's own containers can reach it, never to the internet.

## Security

The image is checked by Evidence Lab's CI on every release and every day. Trivy scans it, and a high or critical advisory that has a fixed version fails the check. pip-audit checks its Python packages, and a high or critical advisory fails the check. Advisories that Debian hasn't fixed yet don't fail the image check, because no build can clear them. They appear in the CI log until a fix is published. See [SECURITY.md](https://github.com/dividor/evidencelab/blob/main/SECURITY.md).

## License

Evidence Lab and this server are released under the MIT License. Each model has its own license: check it on the model's Hugging Face page.
