from models.local_t12 import T12MemoryScope, T12Profile, T12SessionProfile


async def migrate_desktop_memory(connection):
    if connection.dialect.name != "sqlite":
        return
    for model in (T12Profile, T12SessionProfile, T12MemoryScope):
        await connection.run_sync(lambda conn: model.__table__.create(conn, checkfirst=True))
