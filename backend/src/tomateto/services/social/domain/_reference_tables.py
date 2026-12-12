"""Social boundary marker: cross-service ORM/Table references removed in Sprint A.

Social now reads its own `author_posts` read model and uses `contracts.py` Protocols
instead of referencing Identity `User` or Content `Post` tables directly.
"""
