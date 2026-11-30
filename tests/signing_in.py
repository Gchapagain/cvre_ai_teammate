"""Sign in to the app in a screen test (Streamlit AppTest), the same way a person does on the login page."""

PEOPLE = {"admin": ("Administrator", "morgan.admin@example.com", None),
          "broker": ("Broker", "demo.broker@example.com", None),
          "analyst": ("Analyst", "riley.analyst@example.com", "BRK-1001"),
          "dual_broker": ("Broker", "jules.dual@example.com", None),
          "dual_analyst": ("Analyst", "jules.dual@example.com", "BRK-1002")}
ANALYST_NAME = "Riley Analyst (SAMPLE)"


def fill_in(app, role, email, broker_id=None, provider="google"):
    app.button(key=f"login_role_{role.lower()}").click().run()
    app.text_input(key="login_email").set_value(email)
    if broker_id is not None:
        app.text_input(key="login_broker_id").set_value(broker_id)
    app.button(key=f"sign_in_{provider}").click().run()
    return app


def sign_in(app, person="analyst", provider="google"):
    """The analyst by default: they have every screen, for the sample broker's deals."""
    return fill_in(app, *PEOPLE[person], provider=provider)
