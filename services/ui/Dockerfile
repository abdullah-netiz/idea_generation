FROM node:20-alpine AS build
WORKDIR /app
COPY services/ui/package.json services/ui/package-lock.json* ./
RUN npm ci
COPY services/ui/ ./
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine
USER 0
RUN apk upgrade --no-cache
USER 101
COPY services/ui/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
CMD ["nginx", "-g", "daemon off;"]
