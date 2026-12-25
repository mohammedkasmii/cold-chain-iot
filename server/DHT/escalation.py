"""Who is asked to react to an incident (December TP, step 1).

Operator 1 is asked when the counter is above 0, operator 2 above 3, operator 3 above 6.

This says who is *solicited*, not who is *allowed*: in the TP final each role may acknowledge any
incident, so an early acknowledgment by the manager is accepted (see services.acquitter_incident).
"""

# role -> (number used in ack1..3 / message1..3, counter that must be exceeded)
NIVEAUX = {"TECH": (1, 0), "MANAGER": (2, 3), "CEO": (3, 6)}


def role_nouvellement_sollicite(compteur):
    """The role whose turn starts exactly at this counter value (1, 4 or 7), or None."""
    return next((role for role, (_, seuil) in NIVEAUX.items() if compteur == seuil + 1), None)


def roles_sollicites(compteur):
    return [role for role, (_, seuil) in NIVEAUX.items() if compteur > seuil]
