-- esquema pensado para PostgreSQL
CREATE TABLE eventos (
  id SERIAL PRIMARY KEY,
  payload JSONB,
  nota TEXT
);
CREATE INDEX idx_nota ON eventos(nota);
INSERT INTO eventos(nota) VALUES ('x') ON CONFLICT DO NOTHING;
SELECT * FROM eventos;
