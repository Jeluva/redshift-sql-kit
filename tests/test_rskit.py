import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import rskit

CSV = os.path.join(os.path.dirname(__file__), "..", "examples", "ventas.csv")


class T(unittest.TestCase):
    def test_infer(self):
        s = rskit.infer_schema(CSV, "ventas")
        for frag in ["order_id INTEGER NOT NULL", "fecha DATE", "monto DOUBLE PRECISION",
                     "pagado BOOLEAN", "VARCHAR(16)", "SORTKEY(fecha)"]:
            self.assertIn(frag, s)

    def test_copy(self):
        s = rskit.copy_sql("t", "s3://b/p/", "arn:aws:iam::1:role/r", "csv", "us-east-1", True)
        self.assertIn("IGNOREHEADER 1", s)
        self.assertIn("REGION 'us-east-1'", s)

    def test_unload_escapes(self):
        self.assertIn("''AR''", rskit.unload_sql("select 1 where p='AR'", "s3://b/", "r", "parquet"))

    def test_lint(self):
        msgs = " ".join(m for _, m in rskit.lint_text(open(CSV.replace("ventas.csv", "postgres.sql")).read()))
        for k in ["IDENTITY", "SUPER", "indices", "ON CONFLICT"]:
            self.assertIn(k, msgs)


if __name__ == "__main__":
    unittest.main()
