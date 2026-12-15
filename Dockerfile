FROM python:3.12-slim
WORKDIR /app
COPY app.py .
COPY static ./static
ENV PORT=8080 DATABASE_PATH=/data/forever_casual.sqlite3
EXPOSE 8080
CMD ["python","app.py"]
