"""The demo online shop: which services exist and who calls whom."""

from __future__ import annotations

from whydown.domain.models import Call, Service

SERVICES: tuple[Service, ...] = (
    Service(id="storefront", kind="website", name="Shop website", role="The pages customers see."),
    Service(id="gateway", kind="gateway", name="Front door", role="Sends each visitor's request to the right place."),
    Service(id="search", kind="search", name="Search", role="Finds products when customers type a word."),
    Service(id="catalog", kind="shelf", name="Product shelf", role="Knows every product, photo and price."),
    Service(id="recommend", kind="sign", name="Suggestions", role="Picks the 'you may also like' items."),
    Service(id="cart", kind="cart", name="Shopping cart", role="Remembers what each customer wants to buy."),
    Service(id="checkout", kind="checkout", name="Checkout", role="Turns a cart into an order."),
    Service(id="payments", kind="payment", name="Payments", role="Takes the money safely."),
    Service(id="stock", kind="stock", name="Stock room", role="Checks that items are really available."),
    Service(id="delivery", kind="delivery", name="Delivery", role="Works out shipping dates and prices."),
    Service(id="email", kind="message", name="Emails", role="Sends order confirmations."),
    Service(id="products-db", kind="database", name="Product list", role="Stores all product information."),
    Service(id="orders-db", kind="database", name="Order book", role="Stores every order and stock count."),
    Service(id="cart-memory", kind="memory", name="Cart memory", role="Fast short-term memory for carts."),
    Service(id="bank", kind="partner", name="Bank", role="Another company that approves card payments.", external=True),
)

CALLS: tuple[Call, ...] = (
    Call(caller="storefront", callee="gateway"),
    Call(caller="gateway", callee="search"),
    Call(caller="gateway", callee="catalog"),
    Call(caller="gateway", callee="recommend"),
    Call(caller="gateway", callee="cart"),
    Call(caller="gateway", callee="checkout"),
    Call(caller="search", callee="products-db"),
    Call(caller="catalog", callee="products-db"),
    Call(caller="recommend", callee="catalog"),
    Call(caller="cart", callee="cart-memory"),
    Call(caller="checkout", callee="cart"),
    Call(caller="checkout", callee="payments"),
    Call(caller="checkout", callee="stock"),
    Call(caller="checkout", callee="delivery"),
    Call(caller="checkout", callee="email", background=True),
    Call(caller="payments", callee="bank"),
    Call(caller="stock", callee="orders-db"),
)

NAMES = {s.id: s.name for s in SERVICES}
