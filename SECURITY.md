# Reporting a security problem

Please do not open a public issue. Write to support@modelexperiments.com with what you found and how to repeat it.

What matters most:

- a program, server or web page of an agent that gets out of the sandbox, reaches the network, or reads files outside its run
- an API key that shows up in a log, on a page or in an error message
- a prompt or behavior of a model that could do real harm. Please tell the company that makes the model too

`python -m tests.run` includes the tests that try to break out of the sandbox. A new one that succeeds is the best report there is.
