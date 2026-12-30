import { PactV4 } from '@pact-foundation/pact'
import { expect, test } from 'vitest'
import { userPath } from './client'

test('the consumer asks for one user', async () => {
  const pact = new PactV4({ consumer: 'web', provider: 'users' })
  await pact
    .addInteraction()
    .uponReceiving('one user')
    .withRequest('GET', userPath(1))
    .willRespondWith(200)
    .executeTest(async (server) => {
      const answer = await fetch(server.url + userPath(1))
      expect(answer.status).toBe(200)
    })
})
