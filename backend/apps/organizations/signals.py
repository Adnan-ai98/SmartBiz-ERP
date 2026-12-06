"""
Domain signals.

``organization_created`` is sent inside the transaction that creates a new
organization. Later apps (finance: chart of accounts; inventory: default
warehouse; organizations: default roles) connect to it to seed their data.
That way ``organizations`` never imports those apps, and the dependency arrows
keep pointing one way (SYSTEM_ARCHITECTURE §3.3).
"""

from django.dispatch import Signal

# kwargs: organization, owner (User)
organization_created = Signal()
