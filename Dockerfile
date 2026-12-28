FROM python:3.12-slim

WORKDIR /app

ENV AGENT_STATUS_MOCK=1
ENV AGENT_STATUS_BIND=0.0.0.0
ENV PYTHONUNBUFFERED=1

COPY . .

EXPOSE 3350

# Mock mode only: no USB, LAN lights, OpenRGB, speakers, or T3 database.
CMD ["python", "t3_light.py", "mock"]
