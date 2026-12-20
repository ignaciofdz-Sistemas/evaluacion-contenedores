# imagen 

FROM python:3.14.4-slim

WORKDIR /login

COPY ./requirements.txt /login/requirements.txt

RUN pip install --no-cache-dir --upgrade -r /login/requirements.txt

COPY . /login

EXPOSE 8080

CMD ["uvicorn", "main:login", "--host", "0.0.0.0", "--port", "8080"]

