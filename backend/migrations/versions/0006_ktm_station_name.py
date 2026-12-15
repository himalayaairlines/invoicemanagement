"""name the Kathmandu charge-note services "KTM station"

Revision ID: 0006
Revises: 0005
"""
from alembic import op


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Installations that already loaded the Kathmandu charge-note list keep it, under its new name.
    op.execute("""
        UPDATE contracts SET reference = 'KTM-STATION',
               notes = CASE WHEN notes LIKE 'KTM station format:%' THEN notes ELSE 'KTM station format: ' || notes END
         WHERE reference = 'NAC-KTM-GHCN'
           AND NOT EXISTS (SELECT 1 FROM contracts WHERE reference = 'KTM-STATION')
    """)
    op.execute("UPDATE rate_versions SET source_note = replace(source_note, 'NAC-KTM-GHCN', 'KTM-STATION') WHERE source_note LIKE 'NAC-KTM-GHCN%'")
    op.execute("UPDATE service_types SET category = 'KTM station', sgha_section = replace(sgha_section, 'Note line ', 'Line ') WHERE code LIKE 'NAC\\_%'")


def downgrade() -> None:
    pass
