import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, render, screen, fireEvent } from "@testing-library/react";

import ConversationItem from "./ConversationItem";
import websocketService from "../../services/websocketService";
import { setPeekEnabled } from "../../utils/peek";

vi.mock("../../services/websocketService", () => ({
    default: {
        sendChatPeek: vi.fn(),
        sendChatPeekEnd: vi.fn(),
    },
}));

const conversation = {
    id: "conv-1",
    conversation_type: "private",
    other_user: {
        id: "u2",
        display_name: "Sam",
        online_status: "offline",
    },
    last_message: { created_at: new Date().toISOString() },
};

function renderItem(overrides = {}) {
    return render(
        <ConversationItem
            conversation={conversation}
            selected={false}
            onSelect={vi.fn()}
            online={false}
            peeking={false}
            inChat={false}
            {...overrides}
        />,
    );
}

describe("ConversationItem peek", () => {
    beforeEach(() => {
        vi.clearAllMocks();
        vi.useFakeTimers();
        window.localStorage.clear();
    });

    afterEach(() => {
        vi.useRealTimers();
    });

    it("shows the eyes indicator only while being peeked", () => {
        const { rerender } = renderItem();
        expect(
            screen.queryByLabelText("Someone is peeking at this chat"),
        ).toBeNull();

        rerender(
            <ConversationItem
                conversation={conversation}
                selected={false}
                onSelect={vi.fn()}
                online={false}
                peeking
            />,
        );

        expect(
            screen.getByLabelText("Someone is peeking at this chat"),
        ).toBeTruthy();
    });

    it("shows in-chat eyes when someone has the conversation open", () => {
        const { rerender } = renderItem({ inChat: true });
        expect(
            screen.getByLabelText("Someone is in this chat"),
        ).toBeTruthy();

        rerender(
            <ConversationItem
                conversation={conversation}
                selected={false}
                onSelect={vi.fn()}
                online={false}
                peeking={false}
                inChat={false}
            />,
        );
        expect(
            screen.queryByLabelText("Someone is in this chat"),
        ).toBeNull();
    });

    it("sends chat_peek on hold, chat_peek_end on release, and swallows the click", () => {
        const onSelect = vi.fn();
        const { container } = renderItem({ onSelect });
        const row = container.querySelector(".conv-item");

        fireEvent.pointerDown(row, { button: 0, pointerType: "mouse" });
        expect(websocketService.sendChatPeek).not.toHaveBeenCalled();

        act(() => {
            vi.advanceTimersByTime(400);
        });
        expect(websocketService.sendChatPeek).toHaveBeenCalledWith("conv-1");

        fireEvent.pointerUp(row);
        expect(websocketService.sendChatPeekEnd).toHaveBeenCalledWith("conv-1");

        fireEvent.click(row);
        expect(onSelect).not.toHaveBeenCalled();
    });

    it("still opens the chat on a normal click", () => {
        const onSelect = vi.fn();
        const { container } = renderItem({ onSelect });
        const row = container.querySelector(".conv-item");

        fireEvent.pointerDown(row, { button: 0, pointerType: "mouse" });
        fireEvent.pointerUp(row);
        fireEvent.click(row);

        expect(websocketService.sendChatPeek).not.toHaveBeenCalled();
        expect(onSelect).toHaveBeenCalledWith(conversation);
    });

    it("does not peek when Peek a Peek is disabled in Settings", () => {
        setPeekEnabled(false);
        const onSelect = vi.fn();
        const { container } = renderItem({ onSelect });
        const row = container.querySelector(".conv-item");

        fireEvent.pointerDown(row, { button: 0, pointerType: "mouse" });
        act(() => {
            vi.advanceTimersByTime(400);
        });
        expect(websocketService.sendChatPeek).not.toHaveBeenCalled();

        fireEvent.pointerUp(row);
        fireEvent.click(row);
        expect(onSelect).toHaveBeenCalledWith(conversation);
    });
});
