// Страница поиска. Клиентская часть (поле, режимы, выдача) живёт в
// SearchClient.tsx, а сама страница — серверная: под поиском встаёт блок
// популярных тегов, который бэкенд считает по всем пинам.

import { Suspense } from "react";
import { PopularTags } from "@/components/ui/PopularTags";
import { SearchClient } from "./SearchClient";

export default function SearchPage() {
  return (
    <>
      <SearchClient />
      {/* Блок трендов ходит в бэкенд: под Suspense, иначе PPR не может отдать
          оболочку сразу, а навигация на /search перестаёт быть мгновенной. */}
      <Suspense fallback={null}>
        <PopularTags />
      </Suspense>
    </>
  );
}
