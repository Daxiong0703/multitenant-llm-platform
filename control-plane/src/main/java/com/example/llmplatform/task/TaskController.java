package com.example.llmplatform.task;

import com.example.llmplatform.task.TaskContracts.CreateTaskRequest;
import com.example.llmplatform.task.TaskContracts.TaskPage;
import com.example.llmplatform.task.TaskContracts.TaskView;
import com.example.llmplatform.tenant.TenantContext;
import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/v1/tasks")
public class TaskController {
    private final TaskService tasks;

    public TaskController(TaskService tasks) {
        this.tasks = tasks;
    }

    @PostMapping
    @ResponseStatus(HttpStatus.ACCEPTED)
    TaskView create(
            @RequestHeader("Idempotency-Key") String idempotencyKey,
            @Valid @RequestBody CreateTaskRequest request
    ) {
        return tasks.create(TenantContext.require(), idempotencyKey, request);
    }

    @GetMapping("/{taskId}")
    TaskView get(@PathVariable String taskId) {
        return tasks.requireById(TenantContext.require().id(), taskId);
    }

    @GetMapping
    TaskPage list(
            @RequestParam(required = false) String status,
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "20") int size
    ) {
        return tasks.list(TenantContext.require().id(), status, page, size);
    }
}
