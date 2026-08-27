FROM mcr.microsoft.com/playwright/python:v1.49.0-noble
WORKDIR /app
ENV PYTHONUNBUFFERED=1
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN pip install --no-cache-dir "playwright==1.49.0"
COPY test_refresh_cookie.py railway_server.py ./
EXPOSE 8080
CMD ["python", "railway_server.py"]
