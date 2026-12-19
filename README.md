# DataLabel

Навчальний прототип лабораторної роботи № 3 з дисципліни «Стан і перспективи сервіс-орієнтованих обчислень». Вебсервіс напівавтоматичної категоризації CSV: імпорт, прогнозування міток стандартним Label Spreading, ручна перевірка та експорт.

## Компоненти

- Dataset — імпорт та незмінні версії даних.
- Task — налаштування та координація задач.
- Categorization — розрахунок прогнозів.
- Review — перевірка та експорт.
- Nginx — API Gateway; RabbitMQ — асинхронний обмін.

Python, FastAPI, SQLite, scikit-learn, Docker Compose. Авторські алгоритми не використовуються.

## Запуск

Потрібен Docker Desktop (Linux containers) або Docker Engine з Compose. У терміналі відкрийте папку з compose.yaml.

```sh
docker compose up --build -d --wait
docker compose ps
```

Відкрийте http://localhost:8080. Завантажте example/demo.csv, залиште ознаки x1,x2, стовпець category, категорії A,B. Натисніть «Запустити». Після READY підтвердьте A у записі 3, навмисно змініть A на B у записі 4 та експортуйте CSV. Очікувані статуси: 4 ORIGINAL, 6 PREDICTED, 1 CONFIRMED, 1 CORRECTED.

## Тестування

```sh
docker compose exec -T task mkdir -p /app/tests /app/example
docker compose cp tests/smoke.py task:/app/tests/smoke.py
docker compose cp example/demo.csv task:/app/example/demo.csv
docker compose exec -T task python /app/tests/smoke.py --base http://gateway:8080 --out /tmp/docker_evidence
docker compose cp task:/tmp/docker_evidence ./docker_evidence
```

Очікується PASSED 14 / 14. Контейнерний запуск 18.12.2026 пройшов 14/14 перевірок. Тестовий CSV має 12 записів, 8/8 прогнозів збіглися з очікуваними лише на синтетичній вибірці. Допоміжні локальні тести tests/local_run.py та tests/fallback_gateway.py не потрібні для запуску Docker; для них потрібні Python і залежності (для тестового шлюзу — httpx).

## Зупинка

```sh
docker compose down
```

Томи зберігаються; down -v видаляє дані.

## Обмеження

CSV UTF-8 до 2 МБ / 5000 записів, числові ознаки, кожен клас представлений початковою міткою. Навчальна однокористувацька система без автентифікації, TLS, перевіреної відмовостійкості, захисту CSV від формул та навантажувальних тестів. Використовуйте лише локально, на демонстраційних даних. Облікові дані RabbitMQ у compose.yaml призначені тільки для локальної лабораторії.
