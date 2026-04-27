## Testing y cobertura

### Ejecutar tests (sin Postgres)

Usa SQLite para el runner de tests:

```bash
. .venv/bin/activate
export DJANGO_TEST_USE_SQLITE=1
python manage.py test tests
```

### Cobertura

```bash
. .venv/bin/activate
export DJANGO_TEST_USE_SQLITE=1
coverage run --source=apps -m django test tests
coverage report -m
```

### Aceptación (modo estricto)

Solo habilita estas aserciones si tu Excel/mapeo ETL garantizan los números:

```bash
export HB_ACCEPTANCE_STRICT=1
python manage.py test tests.test_acceptance
```

