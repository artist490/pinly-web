// Сезонное оформление: окно Нового года и возможность его выключить.
//
// Почему окно датами, а не флагом в env: праздник наступает сам, а флаг
// забывается. Снег в марте — не «праздничное настроение», а сломанный сайт.
// Окно: 1 декабря — 12 января включительно. Дата берётся по местному времени
// устройства, а не по UTC: человек за компьютером живёт в своём часовом поясе,
// и «у меня 1 декабря, а снега нет» — хуже, чем сутки расхождения на границе.
//
// Выключение: снежинка в настройках (/settings → «Оформление») или ?season=off
// в адресе. Выбор запоминается в localStorage до ?season=on. Это нужно не для
// красоты — сезонное оформление анимировано, и человек вправе убрать движение
// с экрана, не разбираясь в настройках ОС.

import { readString, removeKey, writeString } from "@/lib/storage";

/** Флаг «снег выключен вручную». */
export const SEASON_OFF_KEY = "pinly:season:off";
const ON_KEY = "pinly:season:on";

/**
 * Событие «состояние сезона изменилось». Нужно потому, что переключатель
 * в настройках и снег в SeasonSnow — разные деревья компонентов, а событие
 * storage в одной вкладке не срабатывает: оно приходит только из других.
 */
export const SEASON_CHANGED_EVENT = "pinly:season:changed";

/**
 * Как часто открытая страница перепроверяет окно сезона: снег и карточка
 * настроек должны появиться 1 декабря и исчезнуть 12 января сами.
 */
export const SEASON_CHECK_MS = 60_000;

/** Месяц (1–12) и день, когда сезон включается и когда заканчивается. */
const START = { month: 12, day: 1 };
const END = { month: 1, day: 12 };

/**
 * Внутри ли дата сезонного окна. Аргумент — для тестов и для проверки
 * на клиенте; по умолчанию берётся «сейчас».
 */
export function inSeasonWindow(now: Date = new Date()): boolean {
  const m = now.getMonth() + 1;
  const d = now.getDate();
  // Окно переходит через год: декабрь — это «после начала», январь — «до конца».
  if (m === START.month) return d >= START.day;
  if (m === END.month) return d <= END.day;
  return false;
}

/** Выключил ли человек снег вручную. */
export function seasonMuted(): boolean {
  return readString(SEASON_OFF_KEY) === "1";
}

/**
 * Активен ли сезон с учётом ручного выбора.
 *
 * Возвращает true только если окно открыто: ручное «включить» вне окна
 * (в июле) всё равно не включает снег — иначе получим ту самую «ёлку в мае».
 */
export function seasonActive(now: Date = new Date()): boolean {
  return inSeasonWindow(now) && !seasonMuted();
}

/**
 * Включает или выключает сезон вручную и сообщает об этом подписчикам.
 * Единая точка записи: флаг трогают и настройки, и параметр адреса, и оба
 * должны оповестить снег, иначе он останется в прежнем состоянии до
 * перезагрузки.
 */
export function setSeasonEnabled(enabled: boolean): void {
  if (enabled) {
    removeKey(SEASON_OFF_KEY);
    writeString(ON_KEY, "1");
  } else {
    writeString(SEASON_OFF_KEY, "1");
    removeKey(ON_KEY);
  }
  window.dispatchEvent(new Event(SEASON_CHANGED_EVENT));
}

/**
 * Разбирает ?season=off|on из адреса и сохраняет выбор.
 * Возвращает true, если параметр был и состояние изменилось — вызывающий
 * может перерисовать интерфейс без полной перезагрузки.
 */
export function applySeasonParam(search: string): boolean {
  const value = new URLSearchParams(search).get("season");
  if (value !== "off" && value !== "on") return false;
  setSeasonEnabled(value === "on");
  return true;
}
