# Development web app: the Vite development server (`npm start`), which
# reloads the page when a file changes. docker-compose.yml mounts the source.
# Node 22 LTS, pinned by digest like the Python image's Dockerfile.
FROM node:22-alpine@sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400

WORKDIR /app

# Install exactly the versions in package-lock.json
COPY package.json package-lock.json ./
RUN npm ci

# Copy project files
COPY . .

# Note: datasources.config.json is mounted as a volume in docker-compose.yml

# Expose port
EXPOSE 3000

# Start development server
CMD ["npm", "start"]
