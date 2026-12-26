from alembic import op

revision = "001"
down_revision = None


def upgrade():
    op.execute("""CREATE TABLE care_budget (
        id uuid PRIMARY KEY,
        limit_cents integer NOT NULL CHECK (limit_cents > 0),
        hourly_cents integer NOT NULL CHECK (hourly_cents > 0)
    )""")
    op.execute("""CREATE TABLE care_event (
        budget_id uuid REFERENCES care_budget NOT NULL,
        request_id uuid NOT NULL,
        visit_id uuid NOT NULL,
        version integer NOT NULL CHECK (version > 0),
        minutes integer NOT NULL CHECK (minutes BETWEEN 0 AND 1440),
        charge_cents integer NOT NULL CHECK (charge_cents >= 0),
        delta_cents integer NOT NULL,
        remaining_cents integer NOT NULL CHECK (remaining_cents >= 0),
        position bigint GENERATED ALWAYS AS IDENTITY,
        recorded_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (budget_id,request_id),
        UNIQUE (budget_id,visit_id,version),
        UNIQUE (budget_id,position)
    )""")


def downgrade():
    op.drop_table("care_event")
    op.drop_table("care_budget")
