CREATE TABLE companies   (id serial PRIMARY KEY, name text NOT NULL, inbox text NOT NULL UNIQUE);
CREATE TABLE users       (id serial PRIMARY KEY, company_id int NOT NULL REFERENCES companies,
                          email text NOT NULL UNIQUE, password_hash text NOT NULL);
CREATE TABLE contractors (id serial PRIMARY KEY, company_id int NOT NULL REFERENCES companies,
                          email text NOT NULL);
CREATE TABLE work_orders (id serial PRIMARY KEY, company_id int NOT NULL REFERENCES companies,
                          reference int NOT NULL, title text NOT NULL, unit text NOT NULL,
                          contractor_id int REFERENCES contractors, status text NOT NULL,
                          created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE comments    (id serial PRIMARY KEY, work_order_id int NOT NULL REFERENCES work_orders,
                          author_id int NOT NULL REFERENCES users, body text NOT NULL);
CREATE TABLE outbox      (id serial PRIMARY KEY, recipient text NOT NULL, subject text NOT NULL,
                          sent_at timestamptz);
