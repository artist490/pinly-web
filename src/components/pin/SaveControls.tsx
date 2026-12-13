"use client";

// Кнопка «Сохранить» с выбором доски. Два размера:
// compact — оверлей карточки в ленте, large — страница пина.
//
// Карточка ленты рендерится сотнями, поэтому здесь важна подписка на контекст:
// действия берём из стабильного useBoardsActions, а массив досок — только
// внутри открытого меню (BoardMenu). Иначе сохранение любого пина
// перерисовывало бы все карточки ленты.

import { useEffect, useState } from "react";
import type { Pin } from "@/lib/pin";
import { useBoards, useBoardsActions, useBoardsSelection } from "@/lib/state/boards";
import { useUser } from "@/lib/state/session";
import { boardPinCount } from "@/lib/plural";
import { apiAddGroupPin, apiPostableGroups } from "@/lib/api/groups";
import { IconChevronDown, IconCheck, IconFolder } from "@/components/ui/Icons";
import { useToast } from "@/components/ui/Toast";
import { track } from "@/lib/track";

// mini — компактный выбор доски для ряда действий на странице пина: на 360 px
// название доски в один ряд с «Сохранить» не влезает (остаётся 3 px текста),
// поэтому в кнопке живёт иконка, а имя — в метке, меню и тосте.
export function SaveControls({
  pin,
  size = "compact",
}: {
  pin: Pin;
  size?: "compact" | "large" | "mini";
}) {
  const { setActiveBoardId, createBoard, togglePin, isSavedIn } = useBoardsActions();
  // Только id/название активной доски, без массива: карточка ленты не должна
  // перерисовываться, когда доски меняются целиком.
  const { activeBoardId, activeBoardTitle, ready } = useBoardsSelection();
  const { show } = useToast();
  const [open, setOpen] = useState(false);

  const savedHere = activeBoardId ? isSavedIn(activeBoardId, pin.id) : false;

  // Escape закрывает меню — мышью оно закрывается фоновой подложкой
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  // Быстрое сохранение: в активную доску, а если её нет — заводим «Мою доску»,
  // как было раньше. Список досок для этого не нужен: createBoard сам добавит
  // её в состояние и вернёт готовую запись.
  const quickSave = async () => {
    try {
      let boardId = activeBoardId;
      let title = activeBoardTitle;
      if (!boardId) {
        const board = await createBoard("Моя доска");
        boardId = board.id;
        title = board.title;
      }
      const already = isSavedIn(boardId, pin.id);
      togglePin(boardId, pin);
      setActiveBoardId(boardId);
      // Тост называет доску: без него после нажатия не понять, куда лёг пин.
      if (!already) {
        show(`Сохранено в «${title ?? "Моя доска"}»`);
        track.pinSave(pin.id, boardId, pin.category);
      }
    } catch {
      // причину уже показал store — здесь только гасим неисполненное обещание
    }
  };

  const large = size === "large";
  const mini = size === "mini";
  const triggerClass = mini
    ? "flex h-11 w-11 items-center justify-center gap-0.5 rounded-full bg-surface text-foreground hover:bg-surface-hover"
    : large
      ? "flex min-h-11 items-center gap-1 rounded-full bg-surface px-4 text-sm font-semibold text-foreground hover:bg-surface-hover"
      : "flex min-h-11 max-w-28 items-center gap-2 rounded-full bg-background/95 px-3 text-xs font-semibold text-foreground hover:bg-background";
  const saveClass = savedHere
    ? mini
      ? "flex min-h-11 items-center justify-center rounded-full bg-foreground px-4 text-sm font-semibold text-background"
      : "flex min-h-9 items-center justify-center rounded-full bg-foreground px-3 text-xs font-semibold text-background sm:min-h-11 sm:px-5 sm:text-sm"
    : "flex min-h-11 items-center justify-center rounded-full bg-accent-fill px-4 text-sm font-semibold text-accent-on hover:brightness-110";

  return (
    <div className="relative">
      <div className="flex items-center gap-1">
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-haspopup="menu"
          aria-expanded={open}
          // Название пина в метке обязательно: на странице пина таких
          // переключателей десятки (карточки «похожего»), и без него
          // скринридер не отвечает на вопрос «в доску чего я сохраняю?»
          aria-label={`Доска для сохранения «${pin.title}»: ${activeBoardTitle ?? "выбрать"}`}
          className={triggerClass}
        >
          {mini ? (
            <>
              <IconFolder size={17} />
              <IconChevronDown size={10} />
            </>
          ) : (
            <>
              <span className="truncate">{activeBoardTitle ?? "Доска"}</span>
              <IconChevronDown size={12} />
            </>
          )}
        </button>
        <button
          type="button"
          onClick={quickSave}
          disabled={!ready}
          aria-pressed={savedHere}
          className={saveClass}
        >
          {savedHere ? "Сохранено" : "Сохранить"}
        </button>
      </div>

      {open && (
        <>
          <button
            type="button"
            aria-label="Закрыть выбор доски"
            className="fixed inset-0 z-40 cursor-default"
            onClick={() => setOpen(false)}
          />
          <BoardMenu pin={pin} large={size !== "compact"} onClose={() => setOpen(false)} />
        </>
      )}
    </div>
  );
}

// Меню досок: единственное место, где SaveControls читает список досок.
// Рисуется только при открытом меню, поэтому подписка на boards не держит
// карточки ленты в дереве зависимостей.
function BoardMenu({ pin, large, onClose }: { pin: Pin; large: boolean; onClose: () => void }) {
  const {
    boards,
    setActiveBoardId,
    createBoard,
    togglePin,
    isSavedIn,
  } = useBoards();
  const { user } = useUser();
  const { show } = useToast();
  const [newTitle, setNewTitle] = useState("");
  const [groups, setGroups] = useState<{ id: string; title: string }[]>([]);
  const [savedGroups, setSavedGroups] = useState<Set<string>>(new Set());

  // Группы, куда вошедший может публиковать. Спрашиваем один раз при открытии
  // меню: список меняется редко, а лишний запрос на каждую карточку ленты
  // не нужен.
  useEffect(() => {
    if (!user) return;
    const controller = new AbortController();
    apiPostableGroups(controller.signal)
      .then(setGroups)
      .catch(() => setGroups([]));
    return () => controller.abort();
  }, [user]);

  const saveToGroup = async (groupId: string) => {
    try {
      await apiAddGroupPin(groupId, pin);
      setSavedGroups((prev) => new Set(prev).add(groupId));
      show("Пин добавлен в группу");
    } catch {
      show("Не удалось добавить пин в группу.");
    }
  };

  // Единственный путь «пин лёг в доску»: выбор из меню и быстрое сохранение
  // должны считаться одинаково. togglePin ещё и снимает — это не сохранение.
  const saveTo = (boardId: string) => {
    const already = isSavedIn(boardId, pin.id);
    togglePin(boardId, pin);
    setActiveBoardId(boardId);
    if (!already) track.pinSave(pin.id, boardId, pin.category);
  };

  const submitNewBoard = async () => {
    try {
      const board = await createBoard(newTitle);
      togglePin(board.id, pin);
      track.pinSave(pin.id, board.id, pin.category);
      setActiveBoardId(board.id);
      setNewTitle("");
      onClose();
    } catch {
      // store уже показал тост
    }
  };

  return (
    <div
      role="menu"
      className={
        large
          ? "animate-pop absolute right-0 top-12 z-50 w-64 rounded-2xl bg-background p-3 shadow-overlay ring-1 ring-border-soft"
          : "animate-pop absolute right-0 top-10 z-50 w-60 rounded-2xl bg-background p-3 shadow-overlay ring-1 ring-border-soft"
      }
    >
      <p className="px-1 pb-2 text-xs font-semibold uppercase tracking-wide text-muted">
        Сохранить на доску
      </p>
      <ul className="max-h-52 space-y-0.5 overflow-y-auto">
        {boards.map((board) => {
          const checked = isSavedIn(board.id, pin.id);
          return (
            <li key={board.id}>
              <button
                type="button"
                role="menuitemcheckbox"
                aria-checked={checked}
                onClick={() => saveTo(board.id)}
                className="flex min-h-11 w-full items-center gap-2 rounded-xl px-2 text-left text-sm hover:bg-surface-hover"
              >
                <span
                  className={`grid h-5 w-5 shrink-0 place-items-center rounded-md ${
                    checked ? "bg-accent-fill text-accent-on" : "bg-surface text-transparent"
                  }`}
                >
                  <IconCheck size={12} />
                </span>
                <span className="flex-1 truncate">{board.title}</span>
                <span className="text-xs text-muted">{boardPinCount(board)}</span>
              </button>
            </li>
          );
        })}
      </ul>
      <div className="mt-2 flex gap-1 border-t border-border-soft pt-2">
        <input
          value={newTitle}
          onChange={(e) => setNewTitle(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") submitNewBoard();
          }}
          placeholder="Новая доска…"
          aria-label="Название новой доски"
          className="min-w-0 flex-1 rounded-full bg-surface px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-accent/40"
        />
        <button
          type="button"
          onClick={submitNewBoard}
          disabled={!newTitle.trim()}
          className="rounded-full bg-foreground px-3 py-2 text-sm font-semibold text-background disabled:opacity-40"
        >
          Создать
        </button>
      </div>
      {/* Группы отдельным блоком: это не личная доска, а общая лента
          тематики — смешивать их в одном списке значит путать «моё»
          и «общее». Блок есть только у вошедшего, у кого есть права. */}
      {groups.length > 0 && (
        <div className="mt-2 border-t border-border-soft pt-2">
          <p className="px-1 pb-2 text-xs font-semibold uppercase tracking-wide text-muted">
            В группу
          </p>
          <ul className="max-h-40 space-y-0.5 overflow-y-auto">
            {groups.map((group) => {
              const done = savedGroups.has(group.id);
              return (
                <li key={group.id}>
                  <button
                    type="button"
                    role="menuitemcheckbox"
                    aria-checked={done}
                    onClick={() => saveToGroup(group.id)}
                    className="flex min-h-11 w-full items-center gap-2 rounded-xl px-2 text-left text-sm hover:bg-surface-hover"
                  >
                    <span
                      className={`grid h-5 w-5 shrink-0 place-items-center rounded-md ${
                        done ? "bg-accent-fill text-accent-on" : "bg-surface text-transparent"
                      }`}
                    >
                      <IconCheck size={12} />
                    </span>
                    <span className="flex-1 truncate">{group.title}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}
