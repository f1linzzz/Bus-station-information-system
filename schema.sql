PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS users(
 id INTEGER PRIMARY KEY, login TEXT NOT NULL UNIQUE, salt BLOB NOT NULL, digest BLOB NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('Администратор','Диспетчер','Кассир','Пассажир')),
 name TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS passengers(
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, phone TEXT NOT NULL,
 user_id INTEGER UNIQUE REFERENCES users);
CREATE TABLE IF NOT EXISTS drivers(
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, birth TEXT NOT NULL, phone TEXT NOT NULL,
 license TEXT NOT NULL UNIQUE, category TEXT NOT NULL, expires TEXT NOT NULL,
 hired TEXT NOT NULL, state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS buses(
 id INTEGER PRIMARY KEY, brand TEXT NOT NULL, model TEXT NOT NULL, plate TEXT UNIQUE NOT NULL,
 vin TEXT UNIQUE NOT NULL, year INTEGER NOT NULL, seats INTEGER NOT NULL CHECK(seats BETWEEN 1 AND 90),
 state TEXT NOT NULL, note TEXT);
CREATE TABLE IF NOT EXISTS cities(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS routes(
 id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL, origin INTEGER NOT NULL REFERENCES cities,
 destination INTEGER NOT NULL REFERENCES cities, km INTEGER NOT NULL CHECK(km>0),
 minutes INTEGER NOT NULL CHECK(minutes>0), price INTEGER NOT NULL CHECK(price>0),
 CHECK(origin<>destination));
CREATE TABLE IF NOT EXISTS platforms(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS trips(
 id INTEGER PRIMARY KEY, number TEXT UNIQUE NOT NULL, route INTEGER NOT NULL REFERENCES routes,
 bus INTEGER NOT NULL REFERENCES buses, driver INTEGER NOT NULL REFERENCES drivers,
 platform INTEGER NOT NULL REFERENCES platforms, departure TEXT NOT NULL, arrival TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'Запланирован', delay INTEGER NOT NULL DEFAULT 0,
 reason TEXT DEFAULT '', departed TEXT, arrived TEXT, price INTEGER NOT NULL CHECK(price>0),
 CHECK(arrival>departure));
CREATE INDEX IF NOT EXISTS time_search ON trips(departure,route);
CREATE TABLE IF NOT EXISTS tickets(
 id INTEGER PRIMARY KEY, trip INTEGER NOT NULL REFERENCES trips, passenger INTEGER NOT NULL REFERENCES passengers,
 seat INTEGER NOT NULL CHECK(seat>0), amount INTEGER NOT NULL, sold TEXT NOT NULL,
 seller INTEGER NOT NULL REFERENCES users, refunded TEXT, refund_by INTEGER REFERENCES users);
CREATE UNIQUE INDEX IF NOT EXISTS active_seat ON tickets(trip,seat) WHERE refunded IS NULL;
CREATE INDEX IF NOT EXISTS ticket_owner ON tickets(passenger);
CREATE TABLE IF NOT EXISTS audit_log(
 id INTEGER PRIMARY KEY, stamp TEXT NOT NULL, actor INTEGER REFERENCES users,
 action TEXT NOT NULL, detail TEXT NOT NULL);
CREATE VIEW IF NOT EXISTS board AS
 SELECT t.*, r.code, a.name AS origin, z.name AS destination,
 a.name || ' → ' || z.name AS path, b.plate, b.seats, d.name AS pilot, p.name AS gate,
 (SELECT count(*) FROM tickets x WHERE x.trip=t.id AND x.refunded IS NULL) AS taken,
 datetime(t.departure,t.delay||' minutes') AS expected
 FROM trips t JOIN routes r ON t.route=r.id JOIN cities a ON a.id=r.origin
 JOIN cities z ON z.id=r.destination JOIN buses b ON b.id=t.bus
 JOIN drivers d ON d.id=t.driver JOIN platforms p ON p.id=t.platform;

-- Снимок рейса на момент смены статуса. Для старых записей автор и время неизвестны.
CREATE TABLE IF NOT EXISTS trip_events(
 id INTEGER PRIMARY KEY,
 trip INTEGER NOT NULL REFERENCES trips,
 number TEXT NOT NULL, path TEXT NOT NULL, departure TEXT NOT NULL,
 stamp TEXT, actor INTEGER REFERENCES users,
 status TEXT NOT NULL, delay INTEGER, reason TEXT NOT NULL DEFAULT '',
 CHECK((status='Задерживается' AND delay IS NOT NULL AND delay>0)
       OR (status<>'Задерживается' AND delay IS NULL))
);
CREATE INDEX IF NOT EXISTS trip_history ON trip_events(trip,id);
CREATE INDEX IF NOT EXISTS events_by_day ON trip_events(departure,id);
