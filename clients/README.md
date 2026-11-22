# Клиент общей сцены для FloorHouse

`spatial-scene-client.mjs` работает с существующим объектом `hass` внутри интерфейса HA. Отдельный токен и ещё одна база данных не нужны. Чтение доступно авторизованному пользователю; сохранение требует администратора.

```js
import { SpatialSceneClient, withSchematic, withMetricPosition } from './spatial-scene-client.mjs';

const api = new SpatialSceneClient(this.hass);
let scene = await api.get(); // полная сцена, включая расширения редактора

// Движение карточки dashboard. Метры и высоты не меняются.
const candidate = withSchematic(scene, 'plant:fern', {x:120, y:80});
try {
  scene = await api.replace(candidate);
} catch (error) {
  if (error.code === 'revision_conflict') {
    // Показать конфликт и сравнить с актуальной сценой; не повторять старую
    // snapshot с увеличенной revision без осмысленного слияния.
    const latest = await api.get();
    showConflict(scene, candidate, latest);
  } else throw error;
}

// Физическое измерение отдельным действием редактора.
// Числа демонстрационные; у fern в fixture есть измеренная 3D-геометрия.
const measured = withMetricPosition(scene, 'plant:fern', [1.2, 2.4, 0.8], {
  frame_id:'room:demo', accuracy_m:.05,
  provenance:{method:'survey', source_id:'demo-ruler', timestamp:1, clock_id:'demo-survey'}
});

const unsubscribe = await api.subscribe(({revision}) => showNewRevision(revision));
// В disconnectedCallback: unsubscribe().
```

`get({projection:true})` возвращает строгую метрическую проекцию для `spatial-fusion`. Для сохранения изменений редактора получать полную сцену. `nearby({origin, radius_m, frame_id, kind})` выполняет поиск ближайших объектов, в том числе всех растений группы.

Клиент сохраняет неизвестные поля сцены/редактора, stable IDs и текущую revision; новая revision назначается сервером после durable write. Изменение схемы и изменение измеренных координат — разные функции. Сведения о реальном доме остаются в частном HA, пример репозитория синтетический.

`withMetricPosition` переводит объект внутри той же системы координат: вместе с позицией переводятся его точки наведения, размеры и ориентация сохраняются. Для чистой 2D-метки остаются две координаты, неизвестная высота не достраивается. Смена frame либо переход 3D→2D при зависимых размерах/точках/ориентации требует явного преобразования или замены **всей** metric-геометрии через `replace`; helper не сохраняет старые числа в новой системе координат.

Установка этого файла в существующий FloorHouse — точка интеграции. Этот репозиторий не утверждает, что другой редактор уже импортировал модуль или что реальная база HA мигрирована.

Проверка: `node --test clients/test-spatial-scene-client.mjs`.

Контракт сервера: [scene API](../docs/scene-api.md). Стандартный транспорт: [Home Assistant WebSocket API](https://developers.home-assistant.io/docs/api/websocket/).
