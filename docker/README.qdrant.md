# Evidence Lab Qdrant

Qdrant, the vector database that holds Evidence Lab's search index, built the way Evidence Lab runs it.

The image is built from the official `qdrant/qdrant` image, pinned to an exact digest. The build installs Debian's security updates and removes Qdrant's web dashboard, whose JavaScript packages carried security advisories. Qdrant's API is unchanged, and Evidence Lab uses only the API.

- **Source:** [`docker/qdrant/Dockerfile`](https://github.com/dividor/evidencelab/blob/main/docker/qdrant/Dockerfile) in https://github.com/dividor/evidencelab
- **Main image and setup guide:** [`astrobagel/evidencelab`](https://hub.docker.com/r/astrobagel/evidencelab)
- **Mirror without Docker Hub pull limits:** `ghcr.io/dividor/evidencelab-qdrant`

## Tags

This image has the same tags as `astrobagel/evidencelab`: `X.Y.Z`, `X.Y`, `latest`, `X.Y.Z-rc.N`, `main` and `sha-<commit>`. Run it at the same tag as the main image. Every tag covers `linux/amd64` and `linux/arm64`. The first release with this image is the one after v1.6.12.

## Running it

Evidence Lab's compose files and cloud deployments start it for you. To run it on its own:

```bash
docker run -d -p 127.0.0.1:6333:6333 \
  -e QDRANT__SERVICE__API_KEY=<a long random key> \
  -v /path/to/qdrant-data:/qdrant/storage \
  astrobagel/evidencelab-qdrant:<tag>
```

It listens on port 6333 and keeps its data in `/qdrant/storage`. Always set an API key. Without one, anyone who can reach the port can read and delete the index.

**Upgrading:** Qdrant opens data written by the minor version before its own, and no older. Move one minor version at a time, for example from 1.18 to 1.19, then to 1.20.

## Security

The image is checked by Evidence Lab's CI on every release and every day. Trivy scans it, and a high or critical advisory that has a fixed version fails the check. Advisories that Debian hasn't fixed yet don't fail it, because no build can clear them. They appear in the CI log until a fix is published. See [SECURITY.md](https://github.com/dividor/evidencelab/blob/main/SECURITY.md).

## License

Qdrant is released under the Apache License 2.0. Evidence Lab's build files are released under the MIT License.
