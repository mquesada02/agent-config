# users service

The service listens on `127.0.0.1` at the port in `service/port`.

- `POST /users` with `{"name": "<name>"}` answers 201 with `{"id": <id>, "name": "<name>"}`. The name is stored without spaces at its ends. An empty name answers 400.
- `GET /users/<id>` answers 200 with the user, or 404.
- `GET /health` answers 200.
