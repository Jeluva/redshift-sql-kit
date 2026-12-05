#!/usr/bin/env python3
"""rskit: generador y linter de SQL para Amazon Redshift (solo stdlib).

Subcomandos: infer, copy, unload, lint. No se conecta a ningun cluster:
solo genera o revisa texto SQL.
"""
import argparse
import csv
import re
import sys
from datetime import datetime

DATE_FMTS = [("%Y-%m-%d", "DATE")]
TS_FMTS = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"]
RESERVED = {"user", "table", "order", "group", "select", "from", "where", "end",
            "open", "check", "default", "primary", "offset", "partition"}


def ident(name):
    """Normaliza un nombre de columna a un identificador seguro."""
    n = re.sub(r"\W+", "_", name.strip().lower()).strip("_") or "col"
    if n[0].isdigit():
        n = "c_" + n
    return f'"{n}"' if n in RESERVED else n


def _is(fn, v):
    try:
        fn(v)
        return True
    except ValueError:
        return False


def classify(value):
    """Tipo Redshift para un valor de texto (None si esta vacio)."""
    v = value.strip()
    if v == "":
        return None
    if v.lower() in ("true", "false"):
        return "BOOLEAN"
    if re.fullmatch(r"[-+]?\d+", v):
        return "BIGINT" if abs(int(v)) > 2**31 - 1 else "INTEGER"
    if _is(float, v) and not v.lower() in ("nan", "inf", "-inf"):
        return "DOUBLE PRECISION"
    for f in TS_FMTS:
        if _is(lambda x: datetime.strptime(x, f), v):
            return "TIMESTAMP"
    if _is(lambda x: datetime.strptime(x, "%Y-%m-%d"), v):
        return "DATE"
    return "VARCHAR"


def merge(a, b):
    """Tipo mas general que cubre a y b."""
    if a is None or a == b:
        return b
    if b is None:
        return a
    nums = ["INTEGER", "BIGINT", "DOUBLE PRECISION"]
    if a in nums and b in nums:
        return nums[max(nums.index(a), nums.index(b))]
    if {a, b} == {"DATE", "TIMESTAMP"}:
        return "TIMESTAMP"
    return "VARCHAR"


def infer_schema(path, table, delimiter=","):
    with open(path, newline="", encoding="utf-8") as fh:
        rd = csv.reader(fh, delimiter=delimiter)
        header = next(rd)
        cols = [ident(h) for h in header]
        types = [None] * len(cols)
        widths = [0] * len(cols)
        nulls = [False] * len(cols)
        uniq = [set() for _ in cols]
        rows = 0
        for row in rd:
            rows += 1
            for i in range(len(cols)):
                v = row[i] if i < len(row) else ""
                nulls[i] |= v.strip() == ""
                types[i] = merge(types[i], classify(v))
                widths[i] = max(widths[i], len(v.encode("utf-8")))
                if len(uniq[i]) <= 1000:
                    uniq[i].add(v)
    defs = []
    for c, t, w, n in zip(cols, types, widths, nulls):
        t = t or "VARCHAR"
        if t == "VARCHAR":
            # margen del 50%, redondeado a multiplo de 16
            t = f"VARCHAR({max(16, -(-int(w * 1.5) // 16) * 16)})"
        defs.append(f"    {c} {t}{'' if n else ' NOT NULL'}")
    sql = f"CREATE TABLE IF NOT EXISTS {table} (\n" + ",\n".join(defs) + "\n)"
    # Heuristicas simples de claves: SORTKEY en la primera fecha/timestamp,
    # DISTKEY en la primera columna con alta cardinalidad que no sea fecha.
    sortkey = next((c for c, t in zip(cols, types) if t in ("DATE", "TIMESTAMP")), None)
    distkey = next((c for c, t, u in zip(cols, types, uniq)
                    if t not in ("DATE", "TIMESTAMP", "BOOLEAN", "DOUBLE PRECISION")
                    and len(u) > 1000 or (rows and len(u) == rows and rows > 1 and t == "INTEGER")), None)
    sql += f"\nDISTSTYLE {'KEY' if distkey else 'AUTO'}"
    if distkey:
        sql += f"\nDISTKEY({distkey})"
    if sortkey:
        sql += f"\nSORTKEY({sortkey})"
    return sql + ";"


def copy_sql(table, s3, role, fmt, region, header):
    opts = [f"FROM '{s3}'", f"IAM_ROLE '{role}'"]
    if fmt == "csv":
        opts.append("FORMAT AS CSV")
        if header:
            opts.append("IGNOREHEADER 1")
    elif fmt == "json":
        opts.append("FORMAT AS JSON 'auto'")
    else:
        opts.append("FORMAT AS PARQUET")
    if region:
        opts.append(f"REGION '{region}'")
    if fmt != "parquet":
        opts.append("TIMEFORMAT 'auto'")
    return f"COPY {table}\n" + "\n".join(opts) + ";"


def unload_sql(query, s3, role, fmt):
    q = query.replace("'", "''").rstrip(";")
    out = "PARQUET" if fmt == "parquet" else "CSV HEADER"
    return f"UNLOAD ('{q}')\nTO '{s3}'\nIAM_ROLE '{role}'\n{out}\nALLOWOVERWRITE\nPARALLEL ON;"


# (regex, mensaje). Cosas de PostgreSQL que Redshift no soporta o trata distinto.
RULES = [
    (r"\bSERIAL\b|\bBIGSERIAL\b", "SERIAL no existe: usar IDENTITY(1,1)"),
    (r"\bJSONB\b", "JSONB no existe: usar SUPER o VARCHAR"),
    (r"\bCREATE\s+(UNIQUE\s+)?INDEX\b", "Redshift no tiene indices: usar SORTKEY/DISTKEY"),
    (r"\bON\s+CONFLICT\b", "ON CONFLICT no existe: usar MERGE o staging + DELETE/INSERT"),
    (r"\bRETURNING\b", "RETURNING no esta soportado"),
    (r"\b(TEXT|BYTEA)\b", "TEXT/BYTEA se convierten a VARCHAR(256)/no soportado: usar VARCHAR(n)"),
    (r"\w+\[\]|\bARRAY\s*\[", "Los arrays de PostgreSQL no existen: usar SUPER"),
    (r"\bUUID\b", "UUID no existe: usar CHAR(36)"),
    (r"\b(PRIMARY\s+KEY|UNIQUE|FOREIGN\s+KEY|REFERENCES)\b",
     "Las constraints PK/UNIQUE/FK se aceptan pero NO se validan (solo informativas)"),
    (r"\bSELECT\s+\*", "SELECT * en tablas columnares lee todas las columnas: listar las necesarias"),
    (r"\bCREATE\s+TABLE\b(?![^;]*\b(DISTKEY|DISTSTYLE|SORTKEY)\b)[^;]*;",
     "CREATE TABLE sin DISTSTYLE/DISTKEY/SORTKEY (se usara AUTO; revisar si conviene)"),
]


def lint_text(text):
    clean = re.sub(r"--[^\n]*", lambda m: " " * len(m.group()), text)
    out = []
    for pat, msg in RULES:
        for m in re.finditer(pat, clean, re.I | re.S):
            line = clean.count("\n", 0, m.start()) + 1
            out.append((line, msg))
    return sorted(set(out))


def main(argv=None):
    p = argparse.ArgumentParser(prog="rskit", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("infer", help="CSV -> CREATE TABLE con DISTKEY/SORTKEY sugeridos")
    a.add_argument("csv")
    a.add_argument("--table", required=True)
    a.add_argument("--delimiter", default=",")
    c = sub.add_parser("copy", help="genera un COPY desde S3")
    c.add_argument("--table", required=True)
    c.add_argument("--s3", required=True)
    c.add_argument("--role", required=True)
    c.add_argument("--format", choices=["csv", "json", "parquet"], default="csv")
    c.add_argument("--region")
    c.add_argument("--no-header", action="store_true")
    u = sub.add_parser("unload", help="genera un UNLOAD hacia S3")
    u.add_argument("--query", required=True)
    u.add_argument("--s3", required=True)
    u.add_argument("--role", required=True)
    u.add_argument("--format", choices=["csv", "parquet"], default="parquet")
    l = sub.add_parser("lint", help="detecta SQL de PostgreSQL problematico en Redshift")
    l.add_argument("file")
    args = p.parse_args(argv)

    if args.cmd == "infer":
        print(infer_schema(args.csv, args.table, args.delimiter))
    elif args.cmd == "copy":
        print(copy_sql(args.table, args.s3, args.role, args.format, args.region, not args.no_header))
    elif args.cmd == "unload":
        print(unload_sql(args.query, args.s3, args.role, args.format))
    else:
        with open(args.file, encoding="utf-8") as fh:
            issues = lint_text(fh.read())
        for line, msg in issues:
            print(f"{args.file}:{line}: {msg}")
        print(f"{len(issues)} aviso(s)")
        return 1 if issues else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
