package com.example.llmplatform.config;

import org.springframework.amqp.core.Binding;
import org.springframework.amqp.core.BindingBuilder;
import org.springframework.amqp.core.DirectExchange;
import org.springframework.amqp.core.Queue;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration
public class RabbitTopologyConfig {
    @Bean
    DirectExchange taskExchange(PlatformProperties properties) {
        return new DirectExchange(properties.taskExchange(), true, false);
    }

    @Bean
    Queue taskQueue(PlatformProperties properties) {
        return new Queue(properties.taskQueue(), true);
    }

    @Bean
    Binding taskBinding(
            Queue taskQueue,
            DirectExchange taskExchange,
            PlatformProperties properties
    ) {
        return BindingBuilder.bind(taskQueue)
                .to(taskExchange)
                .with(properties.taskRoutingKey());
    }

    @Bean
    DirectExchange deadLetterExchange(PlatformProperties properties) {
        return new DirectExchange(properties.deadLetterExchange(), true, false);
    }

    @Bean
    Queue deadLetterQueue(PlatformProperties properties) {
        return new Queue(properties.deadLetterQueue(), true);
    }

    @Bean
    Binding deadLetterBinding(
            Queue deadLetterQueue,
            DirectExchange deadLetterExchange,
            PlatformProperties properties
    ) {
        return BindingBuilder.bind(deadLetterQueue)
                .to(deadLetterExchange)
                .with(properties.deadRoutingKey());
    }
}
