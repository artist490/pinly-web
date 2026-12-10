# Фаза 3. Дизайн-система

Результат фазы: набор компонентов, из которых собираются все экраны без
единого нового CSS-правила.

---

## 3.1. Что переносится, а что нет

В вебе 1442 строки `globals.css` и 1679 строк компонентов в
`src/components/ui/`. Разбор по судьбе:

| Файл веба | Строк | Судьба | Комментарий |
|---|---|---|---|
| `Icons.tsx` | 374 | **Перенести** | SVG-пути дословно, обёртка меняется |
| `MasonryGrid.tsx` | ~30 | **Переписать** | CSS-колонок в RN нет |
| `MediaCarousel.tsx` | 385 | **Переписать** | Проще, чем в вебе: `FlatList` |
| `LiquidGlass.tsx` | 209 | **Выкинуть** | displacement-карты для `backdrop-filter` |
| `Splash.tsx` | 220 | **Упростить** | Логотип + fade, без роя мышей |
| `SlideImage.tsx` | ~80 | **Перенести** | `expo-image` вместо `next/image` |
| `Toast.tsx` | ~60 | **Перенести** | Reanimated + SafeArea |
| `SignInGate.tsx` | ~25 | **Перенести** | Тривиально |
| `BottomNav.tsx` | ~70 | **Перенести** | `(tabs)/_layout.tsx` |
| `SearchBar.tsx` | ~90 | **Перенести** | `TextInput` |
| `ThemeToggle.tsx` | ~90 | **Перенести** | Логика та же, без `data-theme` |
| `LogoMark.tsx` | ~40 | **Перенести** | SVG |
| `EmptyState`, `Skeleton` и пр. | — | **Перенести** | |

Правило: если файл состоит из Tailwind-классов — переносить нечего, писать
заново на `StyleSheet`. Если файл содержит логику (состояние, эффекты,
запросы) — логика переносится, разметка переписывается.

---

## 3.2. Иконки

`src/components/ui/Icons.tsx` — 374 строки чистых SVG-путей в сетке 24×24,
штрих без заливки, `strokeWidth` 2 при размере ≤16 и 1.75 иначе.

Создать `src/components/icons.tsx`:

```typescript
import Svg, { Circle, Path, Rect } from "react-native-svg";

type IconProps = { size?: number; color?: string };

// Общая обёртка: те же параметры, что у base() в веб-версии — сетка 24,
// штрих без заливки, толщина зависит от размера. На мелких иконках штрих
// толще, иначе линии сливаются.
function Icon({ size = 16, color = "#111", children }: IconProps & { children: React.ReactNode }) {
  return (
    <Svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke={color}
      strokeWidth={size <= 16 ? 2 : 1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
    >
      {children}
    </Svg>
  );
}

export function IconSearch({ size, color }: IconProps) {
  return (
    <Icon size={size} color={color}>
      <Circle cx="11" cy="11" r="7" />
      <Path d="m16.2 16.2 4.3 4.3" />
    </Icon>
  );
}
```

Перенести **все** иконки из `Icons.tsx`, включая `IconBat` (путь 512×512 —
сменить `viewBox` на `"0 0 512 512"` и `fill="currentColor"` на `fill={color}`).

Исключение: `IconSnowflake` не нужен — сезонного оформления в приложении нет.

`color` передавать из темы, а не хардкодить. В вебе это `currentColor`;
в RN аналога нет, поэтому прокидывать явно.

---

## 3.3. Masonry-лента

### Проблема

Веб (`MasonryGrid.tsx`):

```html
<div className="columns-2 gap-4 sm:columns-3 lg:columns-4 xl:columns-5">
```

`column-fill: balance` в CSS раскладывает карточки по колонкам так, чтобы
высоты сошлись. В React Native CSS-колонок **нет вообще**. `FlatList` с
`numColumns` даёт **сетку с равными рядами** — карточки разной высоты
выглядят дырявыми.

### Решение

Две независимые колонки, распределение по текущей высоте:

```typescript
// Раскладка по двум колонкам. Высоту карточки знаем заранее из пропорции
// пина (width/height) — это ключ: без неё пришлось бы мерить отрисованные
// элементы, а они в FlatList виртуализированы и меняются.
function splitColumns(pins: Pin[], width: number, gap: number): [Pin[], Pin[]] {
  const columns: [Pin[], Pin[]] = [[], []];
  const heights = [0, 0];
  const colWidth = (width - gap) / 2;

  for (const pin of pins) {
    // Кладём в самую короткую колонку — так высоты выравниваются сами,
    // без пересчёта всей раскладки.
    const target = heights[0] <= heights[1] ? 0 : 1;
    columns[target].push(pin);
    // Высота карточки = ширина колонки × (height / width) пина. Размеры
    // берём с фолбэком 800×1200, как pinImageSize в вебе: у пинов из чужих
    // рук их может не быть.
    const [w, h] = pinImageSize(pin);
    heights[target] += (colWidth * h) / w + GAP;
  }
  return columns;
}
```

Рендер: две колонки рядом, каждая — обычный `View` со списком карточек
внутри, вся конструкция в одном `ScrollView`. Так прокрутка общая и колонки
не разъезжаются.

Не пытаться синхронизировать два независимых `FlatList`: они будут
прокручиваться с разной инерцией, и колонки «поедут». Единый `ScrollView`
проще и предсказуемее.

**Важно:** `column-fill: balance` в вебе балансирует **порядок**, то есть
порядок в DOM не совпадает с порядком на экране (это отмечено комментарием в
`MasonryGrid.tsx:17`). При переносе сохранить это поведение: приложение тоже
может показывать не в исходном порядке — так карточки ложатся плотнее.

Для очень длинных лент (бесконечная прокрутка) `ScrollView` начнёт тормозить
после ~300 карточек: он держит все элементы в памяти. Тогда перейти на
`FlashList` (`@shopify/flash-list`) с `masonry`-режимом — он умеет раскладку
переменной высоты и виртуализацию. Но не начинать с него: сначала проверить,
где реально начинаются тормоза.

---

## 3.4. Карусель медиа

Веб (`MediaCarousel.tsx`, 385 строк) — нативный scroll-snap, чтение
`scrollLeft` через `requestAnimationFrame`, гашение клика после свайпа
(`SWIPE_GUARD_MS = 300`), высота коробки по пропорции обложки.

В RN это **проще**, потому что `FlatList` уже умеет paging:

```typescript
<FlatList
  data={slides}
  horizontal
  pagingEnabled
  showsHorizontalScrollIndicator={false}
  keyExtractor={(s) => s.url}
  renderItem={({ item }) => <SlideImage slide={item} />}
  onMomentumScrollEnd={(e) => {
    // Индекс из смещения: width — ширина экрана, слайды ровно по экрану.
    const index = Math.round(e.nativeEvent.contentOffset.x / width);
    setActive(index);
  }}
/>
```

Сохранить из веба:

- **Высота по пропорции обложки**, а не активного слайда. Иначе при
  листании карточка в ленте прыгает по высоте. Это прямо описано в
  комментарии `MediaCarousel.tsx:12`.
- Точки-индикаторы.
- Кнопки вперёд/назад на экране пина (на карточке в ленте их нет).
- Видео: `expo-video`, автоплей **только** активного слайда, пауза при
  уходе с экрана.
- Гашение перехода по карточке после свайпа: в RN `onMomentumScrollEnd` уже
  не путается с `onPress`, поэтому `SWIPE_GUARD_MS` не нужен — но проверить,
  что тап во время инерции не открывает пин.

---

## 3.5. Стекло

`LiquidGlass.tsx` (209 строк) генерирует в рантайме карту смещения и вешает
её на `backdrop-filter: url(#id)`. **Это работает только в Chromium.**
В React Native нет ни `backdrop-filter`, ни SVG-фильтров в этом виде.

Варианты по возрастанию качества:

1. **Плоский полупрозрачный фон** — `rgba(bg, 0.86)` + волосяная кромка.
   Дёшево, честно, не тормозит. **Рекомендую для первой версии.**
2. `expo-blur` → `<BlurView intensity={80} tint="dark">`. Работает, но
   «линзы» на кромке нет — просто размытие. На Android ниже API 31
   размытие может не работать вовсе.
3. Своя имитация: несколько `LinearGradient` по кромке. Много работы,
   результат всё равно не тот.

Взять вариант 1. В `globals.css` есть токены `--glass-bg-strong`
(`color-mix(background 86%, transparent)`) — перенести как константу.

Шапку (`Header.tsx`) сделать обычной `View` с `borderBottomWidth` и фоном
`background` — без стекла. Вкладки — так же. Это снимает и проблему
производительности: размытие под списком из картинок дорого.

---

## 3.6. Заставка

Веб (`Splash.tsx`, 220 строк) — двухфазная: «burst» (рой летучих мышей
вылетает из заставки) и «hidden». Плюс новогодний вариант с ёлкой.

Для приложения: **упростить**. Нативная заставка (`expo-splash-screen`) уже
показывает иконку, пока грузится JS. Дополнительный экран не нужен, а рой
мышей — это 220 строк и 25 `@keyframes` ради 1.8 секунды.

Что сделать: `SplashScreen.preventAutoHideAsync()` → загрузить токен и
первую страницу ленты → `SplashScreen.hideAsync()`. Пользователь видит
иконку ровно столько, сколько нужно для подготовки.

Новогоднее оформление в приложение **не переносить** (см.
[04-screens.md](04-screens.md), раздел «Что не переносим»).

---

## 3.7. Базовые компоненты

Собрать до экранов, иначе каждый экран будет изобретать своё.

| Компонент | Основа | Обязательные требования |
|---|---|---|
| `Button` | `Pressable` | Варианты: filled, outline, ghost, danger. `minHeight: 44` — тап-цель. Состояние `disabled` с `opacity 0.5` |
| `Text` | `Text` | Варианты: h1, h2, body, caption. Цвет из темы, не хардкод |
| `Card` | `View` | `surfaceCard`, `borderRadius: 16`, `borderWidth: 1` |
| `Switch` | `Switch` | `trackColor` из темы, `thumbColor` белый |
| `TextInput` | `TextInput` | `autoCapitalize="none"` для email, `keyboardType`, `returnKeyType` |
| `Skeleton` | `View` + Reanimated | Пульсация прозрачности, не «шиммер» |
| `EmptyState` | `View` | Иконка + заголовок + пояснение + действие |
| `ErrorState` | `View` | Текст ошибки + «Повторить». Текст — из `serverMessage`, если есть |
| `Avatar` | `expo-image` | Круг, фолбэк на инициалы при отсутствии URL |
| `Badge` | `View` | Счётчик непрочитанного, `accentFill` |

Правила доступности, которые нельзя пропускать:

- Каждая интерактивная область ≥ 44×44 (`hitSlop` для мелких иконок).
- `accessibilityRole` и `accessibilityLabel` на всех кнопках.
- `accessibilityState={{ selected }}` на вкладках.
- Не полагаться только на цвет: активная вкладка отличается и весом шрифта.

---

## Критерий готовности фазы

- [ ] Все иконки из веба перенесены, ни одна не потеряна.
- [ ] Лента показывает две колонки без дыр, порядок карточек плотный.
- [ ] Карточка с несколькими слайдами листается, точки работают, высота не
      прыгает при листании.
- [ ] Тема переключается, все компоненты читают цвет из токенов.
- [ ] Тап-цели проверены: ни одного контрола меньше 44 px.
- [ ] Заставка исчезает после загрузки, без «застрял на логотипе».
