// Флаги онбординга в localStorage: вступление и подсказки показываются один
// раз на устройстве. Регистрация снова включает оба — новый аккаунт должен
// увидеть то же, что видит первый визитёр.

import { readString, removeKey, writeString } from "@/lib/storage";

const INTRO_KEY = "pinly:onboarding:intro";
const TOUR_KEY = "pinly:onboarding:tour";

export const introSeen = () => readString(INTRO_KEY) === "1";
export const tourDone = () => readString(TOUR_KEY) === "1";

export function markIntroSeen() {
  writeString(INTRO_KEY, "1");
}

export function markTourDone() {
  writeString(TOUR_KEY, "1");
}

/** Вызывается после регистрации: вступление и подсказки пройдут заново. */
export function resetOnboarding() {
  removeKey(INTRO_KEY);
  removeKey(TOUR_KEY);
}
