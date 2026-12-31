# Reporting a security problem

Don't open a public issue. Write to support@modelexperiments.com with what you found and how to repeat it.

What matters most:

- an agent's program, server or web page that gets out of the sandbox, reaches the network, or reads files outside its run
- an API key that shows up in a log, on a page or in an error message
- a prompt or model behavior that could do real harm. Tell the company that makes the model too

`python -m tests.run` includes the tests that try to break out of the sandbox. A new test that succeeds is the best report you can send.
