// Реквизиты оператора для Политики и Соглашения. Берутся из окружения; без них
// на страницах стоят явные заглушки в квадратных скобках — такой текст нельзя
// публиковать, пока не заполнены переменные PINLY_OPERATOR_* (см. .env.example).
export const OPERATOR = {
  name: process.env.PINLY_OPERATOR_NAME || "[наименование или ФИО оператора]",
  inn: process.env.PINLY_OPERATOR_INN || "[ИНН]",
  address: process.env.PINLY_OPERATOR_ADDRESS || "[адрес оператора]",
  email: process.env.PINLY_OPERATOR_EMAIL || "[e-mail оператора]",
};
