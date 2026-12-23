# Medical Inventory Management System

A full-stack Django application for managing medicine records and stock, with role-based access and a timestamped audit trail. PostgreSQL stores the inventory. MongoDB stores the audit events.

## Technology

| Part | Used |
| --- | --- |
| Backend | Python, Django 5.2, Django REST Framework |
| Inventory data | PostgreSQL |
| Audit events | MongoDB |
| Dashboard | HTML, CSS and JavaScript modules, no build step |

## Run it

You need Docker.

```sh
cp .env.example .env
docker compose up --build -d
docker compose exec web python manage.py seed_demo --password "choose-a-password"
```

Open http://localhost:8000 and sign in as `admin`, `manager`, `pharmacist` or `auditor` with the password you chose.

To start empty instead of with sample data, replace the last command with `docker compose exec web python manage.py createsuperuser`.

### Run Django outside Docker

Python 3.10 or newer is needed.

```sh
cp .env.example .env
docker compose up -d db mongo
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo --password "choose-a-password"
python manage.py runserver
```

### Tests

```sh
python manage.py test
```

The tests need PostgreSQL. The four that check MongoDB itself are skipped if it isn't running.

## Features

- Medicine records with code, strength, form, category, shelf and reorder level
- Stock held in batches, each with its own expiry date
- Receive, issue and adjust stock, with a movement recorded for every change
- Issuing takes the batch that expires first and never uses expired units
- Search, filters and paging
- Staff accounts with four roles
- Audit trail with filters by event, user and date

## Architecture

| Layer | Where |
| --- | --- |
| Presentation | `frontend/` |
| API | `*/views.py`, `*/serializers.py`, `config/urls.py` |
| Business logic | `inventory/operations.py`, `*/services.py`, `accounts/roles.py` |
| Data | `*/models.py` |
| Audit | `audit/` |

### Roles

| | Administrator | Inventory manager | Pharmacist | Auditor |
| --- | :-: | :-: | :-: | :-: |
| View stock and movements | yes | yes | yes | yes |
| Add, edit and archive medicines | yes | yes | | |
| Receive and adjust stock | yes | yes | | |
| Issue stock | yes | | yes | |
| Read the audit trail | yes | | | yes |
| Manage staff accounts | yes | | | |

The policy is one table in `accounts/roles.py`. The API checks it on every request, and an endpoint that doesn't declare what it needs is refused.

### Audit trail

Each event has a UTC timestamp, the user, their role and IP address, the action, the record it touched, and the old and new values. Failed sign-ins and refused requests are recorded too.

A single transaction can't cover both databases. So the event is first saved in PostgreSQL, in the same transaction as the change it describes, and copied to MongoDB after the commit. If MongoDB is down, the change still succeeds and the event waits in a queue. It is sent with the next audited action, or when you run `python manage.py deliver_audit`. Each event has a fixed id, so sending it twice stores it once.

The application has no way to edit or delete events. Someone with direct access to MongoDB still could, so restrict that access in a real deployment. Behind a reverse proxy, the recorded IP address is the proxy's.

### Object-oriented design

| Principle | Example |
| --- | --- |
| Encapsulation | `Batch.add()` and `Batch.remove()` guard the quantity |
| Abstraction | `AuditRepository` hides MongoDB from the rest of the code |
| Inheritance | `ReceiveStock`, `IssueStock` and `AdjustStock` extend `StockOperation` |
| Polymorphism | `StockOperation.execute()` calls each subclass's own `plan()` |

`execute()` locks the medicine row first, so two people can't issue the same units at once.

## API

All paths start with `/api/`. Bodies and responses are JSON.

| Method and path | Purpose |
| --- | --- |
| `POST auth/token/` | Get a token for API clients |
| `POST auth/login/`, `POST auth/logout/` | Browser session |
| `GET auth/me/`, `POST auth/password/` | Current account |
| `GET, POST medicines/` | List or add. Filters: `search`, `category`, `status`, `archived`, `ordering` |
| `GET, PATCH, DELETE medicines/{id}/` | Read, edit or archive |
| `POST medicines/{id}/restore/` | Restore an archived medicine |
| `GET medicines/{id}/batches/` | Batches of a medicine |
| `POST medicines/{id}/receive/` | `batch_number`, `expiry_date`, `quantity`, `note` |
| `POST medicines/{id}/issue/` | `quantity`, optional `batch`, `note` |
| `POST medicines/{id}/adjust/` | `batch`, `counted`, `note` |
| `GET movements/` | Filters: `medicine`, `kind` |
| `GET, POST categories/` | List or add |
| `GET summary/` | Counts for the dashboard |
| `GET audit/` | Filters: `username`, `action`, `entity_type`, `entity_id`, `date_from`, `date_to` |
| `GET, POST users/`, `GET, PATCH users/{id}/` | Staff accounts |
| `GET health/` | Whether both databases answer |

```sh
curl -X POST localhost:8000/api/auth/token/ \
  -H "Content-Type: application/json" \
  -d '{"username": "pharmacist", "password": "choose-a-password"}'

curl -X POST localhost:8000/api/medicines/1/issue/ \
  -H "Authorization: Token YOUR_TOKEN" -H "Content-Type: application/json" \
  -d '{"quantity": 10, "note": "Ward 3"}'
```

## Before real use

Set `DEBUG=false`, a random `SECRET_KEY`, a strong database password, `ALLOWED_HOSTS`, and serve over HTTPS with `HTTPS_ONLY=true` and `CSRF_TRUSTED_ORIGINS`. Turn on authentication in MongoDB. This is an academic project and has not been reviewed against any medical or privacy regulation.

## Future enhancements

- Medicine expiry alerts
- Low-stock notifications
- Barcode-based inventory updates
- Supplier and purchase-order integration
- Advanced inventory analytics
- Automated stock forecasting
- Dashboard reporting

## Credits

The interface font is Atkinson Hyperlegible Next, under the licence in `frontend/static/frontend/fonts/LICENSE`.
