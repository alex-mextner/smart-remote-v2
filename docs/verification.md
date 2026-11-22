# Проверки версии 0.2.0-alpha.1

Дата: 22 ноября 2026. Корпус B, carrier PCB A, Waveshare C6 Touch AMOLED 2.06. Это программные проверки и цифровая геометрия; физическое устройство не было подключено.

## Выполнено в этой ревизии

| Часть | Среда и результат |
|---|---|
| Основная прошивка | Полная компиляция/линковка ESP-IDF 5.5.5, BSP 2.0.0, ESP32-C6, GCC 14.2.0. App 1 165 504 bytes. Все 4 SHA256SUMS совпали. |
| Commissioning-прошивка | Отдельная сборка с BMM150 и USB IMU/MAG diagnostics: 1 170 560 bytes. Стандартный образ эти функции не включает. |
| C-логика | 6 native executables: core gestures/wire, scene, attitude, text, BMM transport, pose v2. C11, strict warnings. Attitude/text дополнительно прошли ASan/UBSan. |
| Основные Python-тесты | 90 passed: core, настоящий HA runtime, durable storage, scene, streaming fusion, HA WebSocket, selection freshness, calibration и standalone scene provider без координатора. |
| Python adapters | 11 passed: pointer/voice, scrcpy golden vectors, startup/ready, backpressure/failure/cleanup; реальные loopback sockets, внешнее устройство заменено. |
| FTM adapter | 4 passed: нормализация настоящим parser spatial-fusion, survey, covariance, boot clocks и дубликаты. |
| JavaScript scene client | 7 passed на Node 24.22.3: CAS, subscriptions, schematic/metric separation, dimensionality, frame guard и aim-point translation. |
| HA framework | Home Assistant 2026.11.2, Python 3.14.10, zigpy 2.4.1, zha 2.4.3, quirks 2.4.1; замены ограничены физическими границами и намеренными сбоями. |
| spatial-fusion | Настоящая библиотека, commit 48eb592bddfb1aeb4e139dea6bda51c14eedf4a5; синтетические события не подменяют физическую трассу. |
| Корпус B | 53 валидных тела после повторного импорта STEP; 25 замкнутых согласованно ориентированных STL. Отдельный pod: 3 тела / 2 STL. |
| CAD зазоры | Ноль статических пересечений выше 0,001 мм³, ход всех клавиш 0/0,15/0,35 мм, световоды, carrier datum и сквозной проход 5 винтов. |
| BOM / Excel | JSON/CSV/XLSX согласованы, формулы пересчитаны: 11 321 RSD base / 12 211 с компасом. Сценарии количества/доставки/компаса проверены. |

Всего в перечисленных Python-группах **105 тестов**, отдельно **7 JavaScript-тестов и 6 C executables**. Это числа программных сценариев, а не измерений устройства. Итоговые hashes исходников и результаты находятся в `docs/validation/final-tests.json`; сборки и их 31 входной hash — в `firmware/validation.json`.

Нормальная прошивка:

```text
firmware/dist/smart_remote_v2.bin
09a3f776b6db9c9c3e47e6defde9d2c0108e3706b770edeb987ccff4389fd311
```

## Сохранённые проверки предыдущей электрической ревизии

Carrier PCB A не менялась: KiCad 9.0.2 ERC 0 errors / 0 warnings, DRC 0 violations / 0 unrouted / 0 footprint errors, включая schematic parity. Оригинальные отчёты остаются в `hardware/validation/`. Новый жгут 2.06 и его TP1/TP2/TP6/TP5 проверены отдельно по официальной схеме; не применять обозначения площадок старой платы 1.8.

Отдельные экспериментальные FTM и стационарные прошивки не менялись: ранее скомпилированы FTM initiator (IDF 5.5.5, 816 896 bytes), LD6004 (841 872), LD6004 + ESPectre (969 632; ESPHome 2026.11.0). Эти результаты не выдаются за новую физическую сессию. Стационарные binary с тестовыми Wi-Fi credentials не распространяются.

## Закрытые дефекты

Независимая проверка воспроизвела и закрыла пять существенных ошибок: отменённая запись могла откатить durable state; потерянные invalid-pose пакеты скрывали потерю ориентации; устаревший SELECT переживал ожидание блокировок; редактирование metric повреждало зависимую геометрию; шумные наблюдения подтверждали неоправданно точный prior. Для каждого есть регрессия. Подробности: `docs/validation/revision-b-review.md`.

Дополнительно калибровка направления сохраняет вертикаль, оценивает только yaw, отклоняет несовместимые системы/геометрию и переносит её угловую ошибку в выбор цели. Внешние координаты и SELECT имеют конечный срок, проверяемый после очереди/сети; смена orientation epoch инвалидирует старую привязку даже при потере отдельных пакетов.

## Физическая приёмка

1. **Посадка и печать.** Bare PCB оценена по artwork; стекло, rear stack, USB и switch offsets требуют измерений и fit coupons. CAD не устанавливает реальные допуски модуля.
2. **Питание.** Полярность переходника, discharge/PCM rating, заряд, нагрев и просадки при OLED + TX + LRA + beeper. I²C fault может удержать включённый beeper до восстановления связи или снятия питания.
3. **IMU и мышь.** Оси установленного QMI, gyro drift, yaw learning, haptic feel и click impulse на реальном хвате. Body-rate X/Z mapping не является полной компенсацией произвольного roll хвата.
4. **Сеть и исполнители.** Реальный ZHA interview, сущности дома, p50/p95/p99 задержек, coexistence, ADB/UHID на конкретном Android, TV voice pairing и PCM от ReSpeaker.
5. **Позиция.** Нужны реально измеренные опоры, независимая XYZ-информация, clocks и контрольная ошибка. RSSI, CSI и radar presence сами по себе не идентифицируют координаты пульта. Магнитометр пока выдаёт µT, не подтверждённый мировой heading.
6. **Батарея.** Нужен минимум 24-часовой профиль фактического тока. Из 500 мА·ч нельзя вывести месяцы работы без среднего тока и стратегии сна. Полностью выключенный пульт не принимает finder.

## Публикация

Новый tag — `v0.2.0-alpha.1`. CI собирает normal и commissioning и проверяет программные suites. Статус workflow относится к конкретному commit. Предыдущий release `v0.1.0-alpha.1` сохраняется без изменений. Release включает исходники, документы, печатные экспорты, Gerber, binary и уведомления о сторонних лицензиях.

На домашние HA, ReSpeaker, телевизор, координатор или принтер ничего не установлено. Заказов и оплат не сделано. Полная матрица требований: `docs/requirements-status.md`.
