FROM node:20-alpine

WORKDIR /app

# The lock file pins every dependency; npm ci installs exactly it (SEC-07).
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./

# The browser calls these addresses, so they are built into the site and must be reachable from the host.
ARG VITE_API_URL=http://localhost:8080
ARG VITE_ANALYTICS_URL=http://localhost:8000
RUN npm run build
# vite writes its bundled config here on every start; the build left the folder owned by root.
RUN mkdir -p node_modules/.vite-temp && chown node:node node_modules/.vite-temp

# The built site with security headers (vite.config.ts, SEC-06), served by an unprivileged user (SEC-11).
# shortcut: vite preview is a small static server, not a hardened one; nginx in front of dist/ for a public deploy.
USER node
EXPOSE 3000
CMD ["npm", "run", "preview", "--", "--host", "0.0.0.0", "--port", "3000"]
