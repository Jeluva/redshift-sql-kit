# redshift-sql-kit

Proyecto de práctica: una CLI chica en Python (solo librería estándar) que ayuda a preparar SQL para **Amazon Redshift**.

## Qué hace

`rskit.py` tiene cuatro subcomandos:

- `infer`: lee un CSV y genera un `CREATE TABLE` con tipos de Redshift, `NOT NULL` donde no hay vacíos, y un `DISTKEY`/`SORTKEY` sugerido con heurísticas simples (SORTKEY en la primera fecha; DISTKEY en una columna entera con valores únicos o de alta cardinalidad).
- `copy`: genera un `COPY` desde S3 (CSV, JSON o Parquet) con `IAM_ROLE`, región y `IGNOREHEADER`.
- `unload`: genera un `UNLOAD` de una consulta hacia S3 (Parquet o CSV), escapando las comillas.
- `lint`: revisa un `.sql` y avisa de cosas de PostgreSQL que Redshift no soporta o trata distinto (`SERIAL`, `JSONB`, índices, `ON CONFLICT`, `TEXT`, arrays, constraints no validadas, `SELECT *`, tablas sin claves de distribución/orden). Devuelve código 1 si hay avisos.

## Cómo correrlo

Requiere Python 3.9 o superior, sin dependencias.

```bash
python3 rskit.py infer examples/ventas.csv --table ventas
python3 rskit.py copy --table ventas --s3 s3://mi-bucket/ventas/ \
  --role arn:aws:iam::123456789012:role/redshift-copy --region us-east-1
python3 rskit.py unload --query "select pais, sum(monto) from ventas group by 1" \
  --s3 s3://mi-bucket/out/ --role arn:aws:iam::123456789012:role/redshift-copy
python3 rskit.py lint examples/postgres.sql
python3 -m unittest discover -s tests
```

## Limitaciones (importante)

- **No se conecta a ningún cluster**: solo genera y revisa texto SQL. Crear un cluster de Redshift exige una cuenta de AWS con tarjeta, y no la usé, así que **no probé el SQL generado contra un Redshift real**. Está escrito según la documentación, pero revisalo antes de ejecutarlo.
- La inferencia de tipos y las claves sugeridas son heurísticas básicas; el `lint` usa expresiones regulares, así que puede tener falsos positivos o negativos.
- Los nombres y rutas de ejemplo (bucket, ARN) son ficticios.
