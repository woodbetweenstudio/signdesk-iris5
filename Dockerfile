FROM python:3.13-slim
WORKDIR /app
COPY app.py check_live.py ./
COPY signdesk ./signdesk
COPY static ./static
COPY media/live-avatar-sample.mp4 ./media/live-avatar-sample.mp4
RUN useradd --create-home --uid 10001 signdesk
USER signdesk
ENV HOST=0.0.0.0 PORT=8080 PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["python3", "app.py"]
