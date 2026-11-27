FROM python:3.14-slim-trixie
ENV PYTHONUNBUFFERED=1

WORKDIR /coordinator

COPY services/coordinator/*.py ./

RUN mkdir -p /faults

CMD ["python", "main.py"]
