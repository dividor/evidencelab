# Development web app: the Vite development server (`npm start`), which
# reloads the page when a file changes. docker-compose.yml mounts the source.
# Node 22 LTS, pinned by digest like the Python image's Dockerfile.
FROM node:22-alpine@sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a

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
