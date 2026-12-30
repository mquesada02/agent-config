from locust import HttpUser, task


class Orders(HttpUser):
    @task
    def orders(self):
        self.client.get("/orders")
