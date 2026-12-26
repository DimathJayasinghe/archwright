# Meal pre-orders: system design

## 1. Context

Parents pre-order school lunches from a phone app. Kitchen staff see the day's orders and print
labels with each child's name and allergy notes. One school uses it today (400 children). Eight
more schools join at the start of next term (about 5,000 children in total).

Ordering closes at 08:00. Most parents order between 07:30 and 08:00.

## 2. Components

One web server runs the API, the admin panel, and the background jobs. PostgreSQL runs on the same
machine. A second machine of the same kind will be added behind a load balancer before the new
schools join. One Redis instance, with persistence turned off to keep it fast, holds login sessions
and the job queue.

## 3. Ordering

1. The app sends the child id, the meal ids, and the price of each meal.
2. The server saves the order with the prices it received and marks it "unpaid".
3. In the same request, the server calls the payment provider, then the email service, then sends
   the label to the kitchen printer, and then answers the app.
4. The payment provider calls `/paid?order_id=...&status=ok` when a payment succeeds. The server
   marks that order "paid".

Some meals have limited portions. The server reads the remaining count, and if it is above zero,
saves the order and writes back the count minus one.

## 4. Reading orders

The app lists a child's orders with `GET /orders?child_id=...`. Parents must be logged in.

## 5. Admin panel

Kitchen staff and school offices use `https://meals.example.test/admin`, reachable from anywhere so
that staff can use it from home. The staff of a school share one password, which is printed on a
card in the kitchen.

## 6. Menus and allergy notes

The menu, including the allergens in each meal, is cached in the app until the parent reinstalls it
or clears its data. Allergy notes for a child are entered by the parent.

## 7. Operations

A nightly job dumps the database to `/var/backups` on the same machine and keeps seven days. We
have not needed a restore so far. Request bodies are written to the server log for debugging and the
logs are kept indefinitely. If something is wrong, a school phones us.

## 8. Decisions

- We use one server because it is cheap and easy to understand.
- We use PostgreSQL because orders and payments must be consistent.
- We store money as integer cents.
- All traffic uses HTTPS.
- The payment provider hosts the card form, so card numbers never reach our server.
