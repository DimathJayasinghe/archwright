FROM python:3.12
RUN apt-get update && apt-get install -y postgresql
WORKDIR /srv
COPY . .
RUN python scripts/check_architecture.py
RUN pip install flask psycopg2-binary requests gunicorn
EXPOSE 8000
CMD service postgresql start && gunicorn -w 4 -b 0.0.0.0:8000 "app:create_app()"
