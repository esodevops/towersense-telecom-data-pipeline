"""Write a reproducible daily export, one row at a time."""
from pathlib import Path
import csv
from scripts import cloud
import random
from faker import Faker

places = [("Gauteng", "Soweto"), ("Western Cape", "Cape Town"),
          ("KwaZulu-Natal", "Durban")]

# Each example has category, sentiment and urgency labels for local training.
examples = [
    ("calls keep dropping", "voice", "negative", "high"),
    ("my call disconnects constantly", "voice", "negative", "high"),
    ("no network since Monday", "coverage", "negative", "high"),
    ("signal completely gone", "coverage", "negative", "high"),
    ("slow mobile data", "data", "negative", "medium"),
    ("internet is very slow", "data", "negative", "medium"),
    ("please check my bill", "billing", "neutral", "low"),
    ("please explain this charge", "billing", "neutral", "low"),
    ("thanks for restoring service", "service", "positive", "low"),
    ("great support thank you", "service", "positive", "low"),
]


def write_row(writer, row):
    writer.writerow(row)
    # Copy every hundredth row so we can practise removing duplicates.
    if row[0] % 100 == 0:
        writer.writerow(row)


def run(day, size):
    folder = Path("data/bronze") / ("batch_id=" + day)
    print("Bronze - writing four CSV files to", folder, flush=True)
    folder.mkdir(parents=True, exist_ok=True)
    fake = Faker()
    fake.seed_instance(42)
    random.seed(day)

    # 1. Towers
    with open(folder / "towers.csv", "w", newline="", encoding="utf8") as file:
        writer = csv.writer(file)
        writer.writerow(["Tower ID", "Site Name", "Province", "City",
                         "Technology", "Install Date", "Status"])

        for number in range(1, 151):
            province, city = places[number % 3]
            technology = random.choice(["4G", "5G"])
            write_row(writer, [number, f" site {number} ", province.upper(),
                               city, technology, "2020-01-01", "active"])

    # 2. Subscribers. Keep their details for the sample complaints.
    people = {}
    with open(folder / "subscribers.csv", "w", newline="", encoding="utf8") as file:
        writer = csv.writer(file)
        writer.writerow(["Subscriber ID", "Full Name", "MSISDN", "Plan Type",
                         "Province", "Activation Date", "Status"])

        for number in range(1, 5001):
            name = fake.name()
            phone = f"071{number:07d}"
            people[number] = (name, phone)
            if number % 2 == 1:
                phone = "+27 " + phone[1:]
            plan = random.choice(["prepaid", "contract", "data-only"])
            province, city = places[number % 3]
            write_row(writer, [number, " " + name.upper(), phone, plan,
                               province, "2022-01-01", "active"])

    # 3. Sessions. Write one at a time so a million rows fit in memory.
    with open(folder / "network_sessions.csv", "w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["Session ID", "Subscriber ID", "Tower ID", "Session Start",
                         "Duration Seconds", "Data MB", "Dropped Call Flag",
                         "Signal dBm", "Session Type"])

        for number in range(1, size + 1):
            if number % 101 == 0:
                tower = 999  # This tower does not exist.
            else:
                tower = random.randint(1, 150)

            if number % 211 == 0:
                start = "invalid"
            else:
                hour = random.randrange(23)
                minute = random.randrange(60)
                start = f"{day} {hour:02}:{minute:02}:00"

            if number % 97 == 0:
                duration = -1
            else:
                duration = random.randint(0, 900)

            signal = random.randint(-105, -65)
            drop_chance = 0.02
            if tower in [1, 2, 3]:
                signal -= 25
                drop_chance = 0.55
            if number % 53 == 0:
                signal = None

            session_type = "data"
            dropped = 0
            if random.random() < 0.6:
                session_type = "voice"
                if random.random() < drop_chance:
                    dropped = 1

            user = random.randint(1, 5000)
            data_mb = round(random.random() * 50, 2)
            write_row(writer, [number, user, tower, start, duration, data_mb,
                               dropped, signal, session_type])

    # 4. Complaints
    with open(folder / "complaints.csv", "w", newline="", encoding="utf8") as file:
        writer = csv.writer(file)
        writer.writerow(["Complaint ID", "Subscriber ID", "Created At",
                         "Channel", "Complaint Text"])

        for number in range(1, 2001):
            user = random.randint(1, 5000)
            name, phone = people[user]
            message = random.choice(examples)[0]
            if number % 5 == 0:
                message += f" - {name} {phone}"
            if number % 71 == 0:
                message = ""
            channel = random.choice(["app", "phone"])
            write_row(writer, [number, user, day + " 23:00:00", channel, message])

    cloud.publish(day, ["bronze"])
